"""lb_bench 테스트: 설정 합치기·검증, 가짜 공간 두 개(방 크기·개수 다름)의 계획, ini 블록·복원, CSV 해석,
화질 지표, 실행기(가짜 프로세스), 보고서 판정"""

import json
import sys
import uuid
from pathlib import Path

import numpy as np
import pytest
import yaml

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
from lb_bench import quality
from lb_bench.apt import SEQUENCE_SECTION, STATIC_SECTION, AptIni, apt_command
from lb_bench.config import (
    DEFAULTS_PATH,
    BenchConfig,
    ConfigError,
    Variant,
    build_segments,
)
from lb_bench.csvprof import CsvProfile, match_outputs
from lb_bench.plan import BenchPlan, plan_hash, sequence_keys
from lb_bench.report import BenchReport
from lb_bench.runner import (
    BenchRunner,
    RunnerError,
    run_keys,
    splice_preserving_newlines,
)
from lb_plan.model import build_model

DT = PIPELINE.parent / "spaces" / "dt-space"
DEFAULTS = yaml.safe_load(DEFAULTS_PATH.read_text(encoding="utf-8"))


# --- 가짜 공간 -------------------------------------------------------------------------
def _space(
    tmp_path: Path,
    name: str,
    width: float,
    depth: float,
    rooms: int,
    bench: dict | None,
    captures: list | None = None,
):
    """가로로 rooms 칸 나눈 직사각형 공간(문·창 없음) → 공간 폴더. captures=[] 이면 촬영 시점 없음"""
    walls = [
        {"id": "W1", "from": [0, 0], "to": [width, 0]},
        {"id": "W2", "from": [width, 0], "to": [width, depth]},
        {"id": "W3", "from": [width, depth], "to": [0, depth]},
        {"id": "W4", "from": [0, depth], "to": [0, 0]},
    ]
    step = width / rooms
    for k in range(1, rooms):
        walls.append(
            {"id": f"W{4 + k}", "from": [step * k, 0], "to": [step * k, depth]}
        )
    spaces = [
        {
            "id": f"R{k + 1:02d}",
            "name": f"room{k + 1}",
            "ceiling_height": 2.6,
            "outline": [
                [step * k + 0.05, 0.05],
                [step * (k + 1) - 0.05, 0.05],
                [step * (k + 1) - 0.05, depth - 0.05],
                [step * k + 0.05, depth - 0.05],
            ],
        }
        for k in range(rooms)
    ]
    plan = {
        "schema_version": 1,
        "building": {"id": name, "name": name},
        "defaults": {"wall_thickness": 0.1},
        "levels": [
            {
                "id": "L1",
                "name": "1",
                "elevation": 0.0,
                "height": 2.6,
                "walls": walls,
                "columns": [],
                "openings": [],
                "slabs": [
                    {
                        "id": "S1",
                        "outline": [
                            [-0.1, -0.1],
                            [width + 0.1, -0.1],
                            [width + 0.1, depth + 0.1],
                            [-0.1, depth + 0.1],
                        ],
                    }
                ],
                "spaces": spaces,
            }
        ],
    }
    d = tmp_path / name
    d.mkdir()
    (d / "floorplan.yaml").write_text(
        yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8"
    )
    scene = {"schema_version": 1}
    if bench is not None:
        scene["bench"] = bench
    if captures is not None:
        scene["captures"] = captures
    (d / "scene.yaml").write_text(
        yaml.safe_dump(scene, allow_unicode=True), encoding="utf-8"
    )
    return d


def _plan(space_dir: Path) -> BenchPlan:
    return BenchPlan.from_model(build_model(space_dir), BenchConfig.load(space_dir))


@pytest.fixture
def two_spaces(tmp_path):
    small = _space(tmp_path, "small-box", 4.0, 3.0, 1, None, captures=[])
    wide = _space(
        tmp_path,
        "wide-hall",
        12.0,
        5.0,
        3,
        {
            "variants": ["sp100", "sp50"],
            "resolutions": ["1280x720"],
            "rooms": {
                "R02": {
                    "cameras": [
                        {
                            "name": "corner",
                            "eye": [7.5, 0.6, 1.7],
                            "at": [4.5, 4.0, 1.0],
                        },
                        {
                            "name": "door",
                            "eye": [4.6, 4.3, 1.6],
                            "at": [7.0, 1.0, 1.2],
                            "fov": 80,
                        },
                    ],
                    "turn_eye": [6.0, 2.5],
                }
            },
            "segments": {"settle_s": 3},
        },
    )
    return small, wide


# --- 설정 -------------------------------------------------------------------------------
def test_defaults_give_sweep_100_to_30_with_repeat():
    cfg = BenchConfig.from_dicts(DEFAULTS, {})
    names = [v.name for v in cfg.variants]
    assert names[:2] == ["sp100", "sp100"] and names[-1] == "sp30"
    assert [v.screen_percentage for v in cfg.variants[1:]] == [
        100,
        90,
        80,
        70,
        60,
        50,
        40,
        30,
    ]
    assert cfg.resolutions == ((1920, 1080), (1280, 720))
    assert cfg.reference == "sp100" and cfg.tolerance_pct == 1.0


def test_override_merges_segments_key_by_key():
    cfg = BenchConfig.from_dicts(DEFAULTS, {"segments": {"tilt_pitch": 20}})
    seg = {s.name: s for s in cfg.segments}
    assert seg["tilt_up"].d_pitch == 20.0
    assert seg["tilt_down"].d_pitch == -40.0  # 아래 자세 −20 으로(위에서 2배)
    assert seg["level_turn"].duration == 24.0  # 기본값 유지
    assert cfg.static_lookup_pitch == 60.0  # 고정 카메라 올려다보기는 따로


@pytest.mark.parametrize(
    ("name", "sp", "cvars", "ini"),
    [
        ("sp70", 70, {"r.ScreenPercentage": "70"}, {}),
        ("rt_off", None, {}, {"r.RayTracing": "False"}),
        ("current", None, {}, {}),
    ],
)
def test_variant_parse(name, sp, cvars, ini):
    v = Variant.parse(name)
    assert (v.screen_percentage, v.cvars, v.ini) == (sp, cvars, ini)


@pytest.mark.parametrize("name", ["sp5", "sp300", "turbo", "SP50"])
def test_variant_parse_rejects(name):
    with pytest.raises(ConfigError, match="판 읽기 실패"):
        Variant.parse(name)


@pytest.mark.parametrize(
    ("override", "match"),
    [
        ({"colour": 1}, "모르는 키"),
        ({"segments": {"spin": 1}}, "모르는 키"),
        ({"rooms": {"R-1": {}}}, "영문·숫자·밑줄"),
        (
            {
                "rooms": {
                    "R01": {
                        "cameras": [{"name": "a b", "eye": [1, 1, 1], "at": [2, 2, 1]}]
                    }
                }
            },
            "영문·숫자·밑줄",
        ),
        (
            {
                "rooms": {
                    "R01": {
                        "cameras": [
                            {
                                "name": "c",
                                "eye": [1, 1, 1],
                                "at": [2, 2, 1],
                                "body": "cctv_c500",
                            }
                        ]
                    }
                }
            },
            "body 미지원",
        ),
        (
            {
                "rooms": {
                    "R01": {"cameras": [{"name": "c", "eye": [1, 1], "at": [2, 2, 1]}]}
                }
            },
            "숫자 3개",
        ),
        ({"rooms": {"R01": {"sequence_camera": "x"}}}, "없어진 키.*turn_eye"),
        ({"rooms": {"R01": {"turn_eye": [1.0]}}}, "turn_eye 는 숫자 2개"),
        ({"rooms": {"R01": {"turn_eye": [1.0, "a"]}}}, "turn_eye 는 숫자 2개"),
        ({"segments": {"tilt_pitch": -5}}, "tilt_pitch 음수"),
        ({"segments": {"turn_yaw": 90}}, "모르는 키"),
        ({"variants": []}, "비어"),
        ({"resolutions": ["1080p"]}, "해상도 읽기 실패"),
    ],
)
def test_config_rejects(override, match):
    with pytest.raises(ConfigError, match=match):
        BenchConfig.from_dicts(DEFAULTS, override)


def test_cli_overrides():
    cfg = BenchConfig.from_dicts(DEFAULTS, {}).with_overrides("sp100, sp50", "1280x720")
    assert [v.name for v in cfg.variants] == ["sp100", "sp50"]
    assert cfg.resolutions == ((1280, 720),)


def test_segments_total_matches_default_sequence():
    # 예열 10 → 수평 24(+360°) → 위로 1(+30°) → 위 24 → 아래로 2(−60°) → 아래 24 → 멈춤 2 = 87 s
    segs = build_segments(DEFAULTS["segments"])
    assert sum(s.duration for s in segs) == 87.0
    assert [(s.name, s.duration, s.d_pitch, s.d_yaw) for s in segs] == [
        ("warmup", 10.0, 0.0, 0.0),
        ("level_turn", 24.0, 0.0, 360.0),
        ("tilt_up", 1.0, 30.0, 0.0),
        ("up_turn", 24.0, 0.0, 360.0),
        ("tilt_down", 2.0, -60.0, 0.0),
        ("down_turn", 24.0, 0.0, 360.0),
        ("settle", 2.0, 0.0, 0.0),
    ]


def test_sequence_keys_every_90_degrees():
    # 회전 구간은 90° 간격 키(6 s 마다), 30 fps. 오일러 원값 LINEAR 보간이라 360° 를 한 번에 걸면 제자리
    cfg = BenchConfig.from_dicts(DEFAULTS, {})
    keys, ranges, total = sequence_keys(cfg)
    assert total == 2610
    assert keys == [
        [0, 0.0, 0.0], [300, 0.0, 0.0],
        [480, 0.0, 90.0], [660, 0.0, 180.0], [840, 0.0, 270.0], [1020, 0.0, 360.0],
        [1050, 30.0, 360.0],
        [1230, 30.0, 450.0], [1410, 30.0, 540.0], [1590, 30.0, 630.0], [1770, 30.0, 720.0],
        [1830, -30.0, 720.0],
        [2010, -30.0, 810.0], [2190, -30.0, 900.0], [2370, -30.0, 990.0], [2550, -30.0, 1080.0],
        [2610, -30.0, 1080.0],
    ]  # fmt: skip
    assert ranges["up_turn"] == [35.0, 59.0] and ranges["settle"] == [85.0, 87.0]


# --- 계획: 가짜 공간 두 개, 설정만 다름 ------------------------------------------------------
def test_two_spaces_get_their_own_plans(two_spaces):
    small, wide = two_spaces
    p1, p2 = _plan(small), _plan(wide)
    assert sorted(p1.rooms) == ["R01"] and sorted(p2.rooms) == ["R01", "R02", "R03"]
    # 지정 카메라·촬영 시점 없는 방: 방 가운데 1.6 m, 긴 축(x) 방향
    r01 = p1.rooms["R01"]
    assert r01["camera"] == "center" and r01["eye_ue"] == [200.0, -150.0, 160.0]
    assert r01["yaw"] == 0.0 and r01["pitch"] == 0.0
    # 방 R02(x 4~8, y 0~5): 세로가 길어 y 방향(UE yaw -90)
    assert (
        _plan(_space(small.parent, "tall", 4.0, 6.0, 1, None, [])).rooms["R01"]["yaw"]
        == -90.0
    )
    # 회전은 방 가운데(촬영 시점·지정 카메라와 무관)
    assert p2.rooms["R01"]["camera"] == p2.rooms["R03"]["camera"] == "center"
    # 지정 카메라 두 개 → 고정 카메라 네 대(front·lookup), 회전 눈은 turn_eye
    labels = [c.label for c in p2.cameras if c.room == "R02"]
    assert labels == [
        "R02_corner_front",
        "R02_corner_lookup",
        "R02_door_front",
        "R02_door_lookup",
    ]
    assert p2.rooms["R02"]["camera"] == "turn_eye" and p2.rooms["R02"]["fov"] == 90.0
    assert p2.rooms["R02"]["eye_ue"] == [600.0, -250.0, 160.0]
    lookup = next(c for c in p2.cameras if c.label == "R02_door_lookup")
    front = next(c for c in p2.cameras if c.label == "R02_door_front")
    assert lookup.pitch == 60.0 and lookup.yaw == front.yaw  # static_lookup_pitch
    # 설정 덮어쓰기(settle 3 s)는 그 공간만
    assert p2.rooms["R02"]["segments_s"]["settle"] == [85.0, 88.0]
    assert p1.rooms["R01"]["segments_s"]["settle"] == [85.0, 87.0]
    assert (
        p1.asset == "SmallBox"
        and p1.map == "/Game/Spaces/SmallBox/Bench/L_SmallBox_Bench"
    )


def test_plan_json_hash_changes_with_camera(two_spaces):
    small, _ = two_spaces
    j1 = _plan(small).to_json()
    assert plan_hash(j1) == plan_hash(json.loads(json.dumps(j1)))
    moved = _space(
        small.parent,
        "small-moved",
        4.0,
        3.0,
        1,
        {
            "rooms": {
                "R01": {
                    "cameras": [
                        {"name": "c", "eye": [1.0, 1.0, 1.6], "at": [3.0, 2.0, 1.0]}
                    ]
                }
            }
        },
    )
    j2 = _plan(moved).to_json()
    j2_same_space = {
        **j2,
        "space_id": j1["space_id"],
        "asset": j1["asset"],
        "map": j1["map"],
        "source_map": j1["source_map"],
        "folder": j1["folder"],
    }
    assert plan_hash(j2_same_space) != plan_hash(j1)


@pytest.mark.parametrize(
    ("eye", "match"),
    [
        ([5.0, 1.0, 1.6], "방 R01 안에 없음"),  # 칸막이 x 4 너머(R02)
        ([3.9, 1.0, 1.6], "여유 부족"),  # 동쪽 칸막이 면에서 0.05 m
        ([2.0, 1.0, 2.55], "여유 부족"),  # 천장 2.6 m 에서 0.05 m
    ],
)
def test_plan_rejects_bad_camera(tmp_path, eye, match):
    d = _space(
        tmp_path,
        "bad-cam",
        8.0,
        3.0,
        2,
        {
            "rooms": {
                "R01": {"cameras": [{"name": "c", "eye": eye, "at": [1.0, 2.0, 1.0]}]}
            }
        },
    )
    with pytest.raises(ConfigError, match=match):
        _plan(d)


@pytest.mark.parametrize(
    ("bench", "match"),
    [
        (
            {"eye_z": 2.55},
            r"회전 눈\(center\) 막힘.*turn_eye",
        ),  # 천장 2.6 m 에서 0.05 m
        ({"rooms": {"R01": {"turn_eye": [3.95, 1.5]}}}, r"회전 눈\(turn_eye\) 막힘"),
    ],
)
def test_plan_rejects_blocked_turn_eye(tmp_path, bench, match):
    d = _space(tmp_path, "blocked-turn", 4.0, 3.0, 1, bench, captures=[])
    with pytest.raises(ConfigError, match=match):
        _plan(d)


def test_plan_rejects_room_not_in_floorplan(tmp_path):
    d = _space(tmp_path, "one", 4.0, 3.0, 1, {"rooms": {"R09": {}}})
    with pytest.raises(ConfigError, match="도면에 없는 방"):
        _plan(d)


def test_dt_space_turn_at_room_center():
    """회전 눈: 방 가운데 R01 (4.825, 8.505, 1.6) m, R02 (4.825, 3.545, 1.6) m, 긴 축(x) 방향 yaw 0.
    고정 카메라(촬영 시점)는 그대로: 지난 bench.json 의 R01·R02 시점 각도"""
    p = _plan(DT)
    r01, r02 = p.rooms["R01"], p.rooms["R02"]
    assert r01["eye_ue"] == pytest.approx([482.5, -850.5, 160.0])
    assert r02["eye_ue"] == pytest.approx([482.5, -354.5, 160.0])
    assert (r01["yaw"], r01["pitch"], r02["yaw"], r02["pitch"]) == (0.0, 0.0, 0.0, 0.0)
    assert r01["camera"] == r02["camera"] == "center" and r01["fov"] == 90.0
    cams = {c.label: c for c in p.cameras}
    r01v, r02v = cams["R01_view_front"], cams["R02_view_front"]
    assert r01v.eye_ue == (920.0, -980.0, 170.0)
    assert [round(r01v.pitch, 2), round(r01v.yaw, 2)] == [-5.09, 163.18]
    assert [round(r02v.pitch, 2), round(r02v.yaw, 2)] == [-4.31, -142.96]
    assert [c.label for c in p.cameras] == [
        "R01_view_front",
        "R01_view_lookup",
        "R02_view_front",
        "R02_view_lookup",
    ]


# --- ini 블록 ----------------------------------------------------------------------------
def test_ini_block_matches_plan(two_spaces):
    _, wide = two_spaces
    pj = _plan(wide).to_json()
    block = AptIni.block(pj)
    assert block.startswith(AptIni.BEGIN) and block.rstrip().endswith(AptIni.END)
    combos = [
        line
        for line in block.splitlines()
        if line.startswith("+MapsAndSequencesToTest")
    ]
    assert len(combos) == len(pj["rooms"]) == 3
    for rid, room in pj["rooms"].items():
        leaf = room["sequence"].rsplit("/", 1)[-1]
        assert f'ComboName="{rid}"' in block and f"{room['sequence']}.{leaf}" in block
    assert (
        "+MapsToTest=/Game/Spaces/WideHall/Bench/L_WideHall_Bench.L_WideHall_Bench"
        in block
    )
    assert (
        "WarmUpTime=10.0" in block
        and "SoakTime=5.0" in block
        and "CooldownTime=1.0" in block
    )
    assert "SequenceStartDelay=5.0" in block


@pytest.mark.parametrize("base", ["[A]\nx=1\n", "[A]\nx=1\n\n" + "OLD\n"])
def test_splice_without_and_with_existing_block(base):
    pj = {
        "map": "/Game/S/Bench/L",
        "rooms": {"R01": {"sequence": "/Game/S/Bench/LS"}},
        "sequence_start_delay_s": 5.0,
        "static_times": {"warmup_s": 1.0},
    }
    block = AptIni.block(pj)
    once = AptIni.splice(base, block)
    assert once.count(AptIni.BEGIN) == 1 and once.startswith(base.rstrip("\n"))
    other = AptIni.block({**pj, "map": "/Game/T/Bench/L"})
    twice = AptIni.splice(once, other)  # 있으면 바꿈(블록은 늘 하나)
    assert (
        twice.count(AptIni.BEGIN) == 1
        and "/Game/T/" in twice
        and "/Game/S/Bench/L." not in twice
    )
    assert AptIni.strip(twice).rstrip("\n") == base.rstrip("\n")


@pytest.mark.parametrize("section", [SEQUENCE_SECTION, STATIC_SECTION])
def test_splice_rejects_hand_written_section(section):
    with pytest.raises(ValueError, match="손으로 쓴 곳"):
        AptIni.splice(f"[{section}]\nx=1\n", "B\n")


def test_committed_ini_has_no_block():
    ini = PIPELINE.parent / "Test" / "Config" / "DefaultEngine.ini"
    assert AptIni.BEGIN not in ini.read_text(encoding="utf-8")


def test_apt_command_offscreen_with_variant(tmp_path):
    cmd = apt_command(
        tmp_path / "ue.exe",
        tmp_path / "p.uproject",
        "static",
        (1920, 1080),
        Variant.parse("sp30"),
    )
    assert (
        "-RenderOffscreen" in cmd
        and "-windowed" not in cmd
        and "-deterministic" not in cmd
    )
    assert "-gauntlet=AutomatedPlacedStaticCameraPerfTest" in cmd
    assert next(c for c in cmd if c.startswith("-ExecCmds=")).endswith(
        "r.ScreenPercentage 30"
    )
    rt = apt_command(
        tmp_path / "ue.exe",
        tmp_path / "p.uproject",
        "sequence",
        (1280, 720),
        Variant.parse("rt_off"),
    )
    assert "-ini:Engine:[/Script/Engine.RendererSettings]:r.RayTracing=False" in rt


# --- CSV ---------------------------------------------------------------------------------
def _csv_profile(frames, late_col=True, passes=("GPU/Lumen",)) -> str:
    """실제 출력과 같은 모양: 첫 줄 머리, 프레임 줄, 끝에 열이 늘어난 완전한 머리 + [HasHeaderRowAtEnd]"""
    head = ["EVENTS", "FrameTime", "GPUTime", *passes]
    lines = [",".join(head)]
    for f in frames:
        lines.append("," + ",".join(str(v) for v in f) + (",0.5" if late_col else ""))
    lines.append(",".join(head + (["GPU/ShadowDepths"] if late_col else [])))
    lines.append("[HasHeaderRowAtEnd],1,[platform],Windows")
    return "\n".join(lines) + "\n"


def test_summary_reads_end_header_and_passes():
    prof = CsvProfile.parse(_csv_profile([(30.0, 29.0, 10.0)] * 4))
    s = prof.summary()
    assert s["frames"] == 4 and s["FrameTime"] == {
        "mean": 30.0,
        "p95": 30.0,
        "max": 30.0,
    }
    assert s["fps_mean"] == pytest.approx(33.3)
    assert s["passes"] == {"Lumen": 10.0, "ShadowDepths": 0.5}  # 끝 머리에만 있는 열도


def test_parse_without_end_header():
    prof = CsvProfile.parse("EVENTS,FrameTime\n,10\n,20\n")
    assert prof.summary()["FrameTime"]["mean"] == 15.0


def test_parse_rejects_empty():
    with pytest.raises(ValueError, match="CSV 읽기 실패"):
        CsvProfile.parse("")


def test_segments_bins_turn():
    # 예열 0.5 s(10 ms × 50) 뒤 level_turn 0.5~1.5 s: 앞 0.5 s 50 ms, 뒤 0.5 s 10 ms. 멈춤(settle)은 묶지 않음
    frames = (
        [(10.0, 9.0, 0.0)] * 50 + [(50.0, 49.0, 0.0)] * 10 + [(10.0, 9.0, 0.0)] * 50
    )
    out = CsvProfile.parse(_csv_profile(frames)).segments(
        {"warmup": [0.0, 0.5], "level_turn": [0.5, 1.5], "settle": [1.5, 1.6]}
    )
    assert "warmup" not in out and "bins" not in out["settle"]
    bins = out["level_turn"]["bins"]
    assert [b["t"] for b in bins] == [0.0, 0.5]
    assert (
        bins[0]["fps"] < 25.0 and bins[1]["fps"] > 80.0
    )  # 경계 프레임 하나는 이웃 묶음으로 갈 수 있음
    assert "Lumen" in out["level_turn"]["passes"]


def test_segments_reject_short_recording():
    with pytest.raises(ValueError, match="시퀀스"):
        CsvProfile.parse(_csv_profile([(10.0, 10.0, 0.0)] * 5)).segments(
            {"a": [0.0, 2.0]}
        )


def test_match_outputs_by_suffix():
    names = [
        "++UE5_WindowsEditor__Sequence_R01.csv",
        "++UE5_WindowsEditor__Sequence_R02.csv",
        "++UE5+Release-5.7-CL-51494982_WindowsEditor__StaticCamera_R02_view_front.csv",
    ]
    assert match_outputs(names, ["R01", "R02"], "Sequence") == {
        "R01": names[0],
        "R02": names[1],
    }
    assert match_outputs(
        names, ["R02_view_front", "R01_view_front"], "StaticCamera"
    ) == {"R02_view_front": names[2]}


# --- 화질 -------------------------------------------------------------------------------
def test_quality_identical_and_degraded():
    rng = np.random.default_rng(0)
    a = rng.uniform(0, 255, (60, 80))
    assert quality.ssim(a, a) == pytest.approx(1.0)
    assert quality.loss(a, a) == pytest.approx(0.0, abs=1e-9)
    assert quality.psnr(a, a) == float("inf")
    blurred = (a + np.roll(a, 1, 0) + np.roll(a, 1, 1) + np.roll(a, (1, 1), (0, 1))) / 4
    noisy = np.clip(a + rng.normal(0, 40, a.shape), 0, 255)
    assert 0 < quality.loss(a, blurred) and quality.psnr(a, noisy) < 30
    with pytest.raises(ValueError, match="크기 다름"):
        quality.ssim(a, a[:, :70])


def test_ssim_matches_reference_formula_on_constant_images():
    a, b = np.full((10, 10), 100.0), np.full((10, 10), 120.0)
    want = (2 * 100 * 120 + quality.C1) / (100**2 + 120**2 + quality.C1)
    assert quality.ssim(a, b) == pytest.approx(want)


def test_load_luma(tmp_path):
    from PIL import Image

    p = tmp_path / "x.png"
    Image.new("RGB", (8, 8), (255, 255, 255)).save(p)
    assert quality.load_luma(p) == pytest.approx(np.full((8, 8), 255.0))


# --- 실행기 -------------------------------------------------------------------------------
def test_run_keys_number_repeats():
    assert run_keys(["sp100", "sp100", "sp50", "sp100"]) == [
        "sp100",
        "sp100#2",
        "sp50",
        "sp100#3",
    ]


def _project(tmp_path, crlf=True) -> Path:
    proj = tmp_path / "proj" / "P.uproject"
    (proj.parent / "Config").mkdir(parents=True)
    proj.write_text("{}", encoding="utf-8")
    body = "[A]\r\nx=1\r\n" if crlf else "[A]\nx=1\n"
    (proj.parent / "Config" / "DefaultEngine.ini").write_bytes(body.encode("utf-8"))
    return proj


def _mini_plan() -> dict:
    return {
        "map": "/Game/S/Bench/L_S_Bench",
        "sequence_start_delay_s": 5.0,
        "static_times": {"warmup_s": 1.0, "soak_s": 1.0, "cooldown_s": 1.0},
        "rooms": {
            "R01": {
                "sequence": "/Game/S/Bench/LS_R01",
                "segments_s": {"warmup": [0.0, 0.1], "level_turn": [0.1, 0.3]},
            }
        },
        "cameras": [
            {"label": "R01_view_front", "room": "R01"},
            {"label": "R01_view_lookup", "room": "R01"},
        ],
    }


class FakeGame:
    """가짜 게임 프로세스: 컨트롤러 종류에 맞는 CSV·PNG 를 Saved 에 만들고 ini 를 기록"""

    def __init__(self, project: Path, fail: set | None = None, fps: dict | None = None):
        self.saved = project.parent / "Saved"
        self.ini = project.parent / "Config" / "DefaultEngine.ini"
        self.fail = fail or set()
        self.fps = fps or {}
        self.calls = []
        self.ini_seen = []

    def __call__(self, cmd, env, log_path, timeout):
        n = uuid.uuid4().hex[:8]  # 재개 때 새 가짜 게임이 같은 이름을 쓰지 않게
        self.calls.append(cmd)
        self.ini_seen.append(self.ini.read_text(encoding="utf-8"))
        kind = (
            "Sequence"
            if any("AutomatedSequencePerfTest" in c for c in cmd)
            else "StaticCamera"
        )
        sp = next(
            (
                c.rsplit(" ", 1)[-1]
                for c in cmd[-1].split(",")
                if "ScreenPercentage" in c
            ),
            "100",
        )
        if (kind, sp) in self.fail:
            return 3
        csv_dir = self.saved / "Profiling" / "CSV"
        csv_dir.mkdir(parents=True, exist_ok=True)
        ft = 1000.0 / self.fps.get(sp, 50.0)
        frames = [(ft, ft - 1, 1.0 * int(sp) / 100, 2.0 * int(sp) / 100)] * 40
        text = _csv_profile(
            frames,
            late_col=False,
            passes=("GPU/TemporalSuperResolution", "GPU/BasePass"),
        )
        if kind == "Sequence":
            (csv_dir / f"{n}_x__Sequence_R01.csv").write_text(text, encoding="utf-8")
        else:
            shots = self.saved / "Screenshots" / "Win"
            shots.mkdir(parents=True, exist_ok=True)
            from PIL import Image

            for label in ("R01_view_front", "R01_view_lookup"):
                (csv_dir / f"{n}_x__StaticCamera_{label}.csv").write_text(
                    text, encoding="utf-8"
                )
                img = np.full((40, 60, 3), 128, dtype=np.uint8)
                img[::2, ::2] = (
                    255 if sp == "100" else 128 + int(sp)
                )  # 배율이 낮을수록 무늬가 흐려짐
                Image.fromarray(img).save(shots / f"{label}_{n}.png")
        return 0


def _runner(tmp_path, game=None, plan=None):
    proj = _project(tmp_path)
    plan = plan or _mini_plan()
    game = game or FakeGame(proj)
    r = BenchRunner(
        plan, plan_hash(plan), tmp_path / "ue.exe", proj, tmp_path / "build", game
    )
    return r, game


def test_ini_written_during_run_and_restored_byte_exact(tmp_path):
    r, game = _runner(tmp_path)
    before = r.ini.read_bytes()
    out = r.collect(((640, 360),), (Variant.parse("sp100"),))
    assert out["ok"], out["errors"]
    assert all(AptIni.BEGIN in seen for seen in game.ini_seen)  # 실행 중에는 블록 있음
    assert r.ini.read_bytes() == before  # 끝나면 원문 그대로(CRLF 포함)
    assert not r.ini_backup.exists()


def test_ini_restored_when_run_raises(tmp_path):
    def boom(cmd, env, log_path, timeout):
        raise KeyboardInterrupt

    r, _ = _runner(tmp_path, game=boom)
    before = r.ini.read_bytes()
    with pytest.raises(KeyboardInterrupt):
        r.collect(((640, 360),), (Variant.parse("sp100"),))
    assert r.ini.read_bytes() == before and not r.ini_backup.exists()


def test_game_user_settings_restored_after_run(tmp_path):
    """게임이 끝날 때 GameUserSettings.ini 에 쓴 확장성 값이 남지 않음"""
    r, game = _runner(tmp_path)
    gus = r.user_config / "WindowsEditor" / "GameUserSettings.ini"
    gus.parent.mkdir(parents=True)
    gus.write_bytes(b"[ScalabilityGroups]\r\nsg.ShadowQuality=3\r\n")
    before = gus.read_bytes()

    def saving_game(cmd, env, log_path, timeout):
        code = game(cmd, env, log_path, timeout)
        gus.write_bytes(b"[ScalabilityGroups]\r\nsg.ShadowQuality=2\r\n")
        return code

    r.run_process = saving_game
    r.collect(((640, 360),), (Variant.parse("sp100"),))
    assert gus.read_bytes() == before and not r.user_backup_dir.exists()


def test_backup_from_killed_run_is_restored_first(tmp_path):
    r, _ = _runner(tmp_path)
    original = r.ini.read_bytes()
    # 강제 종료 흉내: 블록이 든 ini 와 원문 백업이 남음
    r.ini_backup.parent.mkdir(parents=True)
    r.ini_backup.write_bytes(original)
    r.ini.write_bytes(splice_preserving_newlines(original, AptIni.block(r.plan)))
    assert r.restore_ini() is True
    assert r.ini.read_bytes() == original and not r.ini_backup.exists()
    assert r.restore_ini() is False


def test_splice_preserving_newlines_keeps_crlf():
    raw = b"[A]\r\nx=1\r\n"
    new = splice_preserving_newlines(raw, "B1\nB2\n")
    assert (
        new.startswith(raw)
        and b"B1\r\nB2\r\n" in new
        and b"\n" not in new.replace(b"\r\n", b"")
    )


def test_collect_writes_each_run_and_resume_skips_done(tmp_path):
    r, _ = _runner(tmp_path)
    r.run_process = FakeGame(r.project, fail={("Sequence", "50")})
    variants = (Variant.parse("sp100"), Variant.parse("sp100"), Variant.parse("sp50"))
    out = r.collect(((640, 360),), variants)
    assert list(out["runs"]) == ["640x360_sp100", "640x360_sp100#2", "640x360_sp50"]
    assert not out["ok"] and any("sp50" in e for e in out["errors"])
    saved = json.loads(r.runs_path.read_text(encoding="utf-8"))
    assert saved["plan_hash"] == r.plan_hash
    # 반복 판 사진이 덮이지 않음(sp100#2 → 폴더 sp100_2)
    shots = sorted(
        p.parent.name
        for p in (tmp_path / "build" / "bench" / "R01").rglob("R01_view_front.png")
    )
    assert shots == ["640x360_sp100", "640x360_sp100_2", "640x360_sp50"]
    # 재개: 끝난 두 판은 건너뛰고 실패한 판만 다시
    retry = FakeGame(r.project)
    r.run_process = retry
    out2 = r.collect(((640, 360),), variants, resume=True)
    assert out2["ok"] and len(retry.calls) == 2  # sp50 의 sequence·static


def test_resume_refuses_changed_plan(tmp_path):
    r, _ = _runner(tmp_path)
    r.collect(((640, 360),), (Variant.parse("sp100"),))
    changed = {**r.plan, "sequence_start_delay_s": 9.0}
    r2 = BenchRunner(
        changed, plan_hash(changed), r.exe, r.project, r.build_dir, r.run_process
    )
    with pytest.raises(RunnerError, match="계획이 바뀜"):
        r2.collect(((640, 360),), (Variant.parse("sp100"),), resume=True)


# --- 보고서 -------------------------------------------------------------------------------
def _report(tmp_path, fps=None, variants=("sp100", "sp100", "sp70", "sp50", "sp30")):
    r, _ = _runner(tmp_path)
    r.run_process = FakeGame(
        r.project, fps=fps or {"100": 30.0, "70": 40.0, "50": 50.0, "30": 60.0}
    )
    runs = r.collect(((640, 360),), tuple(Variant.parse(v) for v in variants))
    return BenchReport(runs, r.plan, "sp100", jobs=2)


def test_report_sweet_spot_within_noise_plus_tolerance(tmp_path):
    rep = _report(tmp_path)
    res = rep.build(tolerance=1.0)
    rows = res["table"]["R01"]["640x360"]
    assert rows["sp100"]["loss_pct"] == 0.0 and rows["sp100#2"][
        "loss_pct"
    ] == pytest.approx(0.0, abs=1e-6)
    losses = [rows[k]["loss_pct"] for k in ("sp70", "sp50", "sp30")]
    assert all(v > 0 for v in losses)
    spot = res["sweet_spot"]["R01"]["640x360"]
    assert spot["noise_floor_pct"] == pytest.approx(0.0, abs=1e-6)
    # 후보는 기준 판 포함 배율 판 전부(아무것도 못 지키면 기준 판 그대로가 답)
    allowed = [
        k
        for k in ("sp100", "sp70", "sp50", "sp30")
        if rows[k]["loss_pct"] <= spot["limit_pct"]
    ]
    assert spot["key"] == max(allowed, key=lambda k: rows[k]["fps"])
    assert "정지 화질 기준" in spot["basis"]
    # 회전 구간 0.5 s 묶음 FPS 최솟값(스칼라), 없는 구간은 None
    turn = rows["sp70"]["turn_min_fps"]
    assert set(turn) == {"level_turn", "up_turn", "down_turn"}
    assert isinstance(turn["level_turn"], float) and turn["up_turn"] is None
    assert spot["turn_min_fps"] == rows[spot["key"]]["turn_min_fps"]
    big = rep.sweet_spot(tolerance=100.0)["R01"]["640x360"]
    assert big["key"] == "sp30" and big["fps_gain_pct"] == pytest.approx(100.0)


def test_report_monotonic_ok_and_warns_on_reversal(tmp_path):
    rep = _report(tmp_path)
    rep.build(1.0)
    assert rep.results["warnings"] == []  # 가짜 게임은 배율에 비례해 패스 시간이 줆
    rows = rep.results["table"]["R01"]["640x360"]
    rows["sp50"]["base_ms"] = (
        rows["sp70"]["base_ms"] + 0.01
    )  # 노이즈(0.05 ms) 안 역전: 경고 없음
    assert rep.monotonic_warnings() == []
    rows["sp50"]["base_ms"] = rows["sp70"]["base_ms"] + 1.0
    warns = rep.monotonic_warnings()
    assert len(warns) == 1 and "sp70" in warns[0] and "sp50" in warns[0]


def test_report_without_repeat_warns_noise_floor(tmp_path):
    rep = _report(tmp_path, variants=("sp100", "sp50"))
    spot = rep.build(1.0)["sweet_spot"]["R01"]["640x360"]
    assert spot["noise_floor_pct"] is None and "반복 없음" in spot["warning"]


def test_report_writes_graph_and_sheets(tmp_path):
    rep = _report(tmp_path)
    out = rep.write(tmp_path / "results", 1.0)
    assert Path(out["graph"]).stat().st_size > 1000
    names = sorted(Path(p).name for p in out["sheets"])
    assert names == [
        "bench_compare_R01_640x360_view_front.png",
        "bench_compare_R01_640x360_view_lookup.png",
    ]
    saved = json.loads(
        (tmp_path / "results" / "bench_quality.json").read_text(encoding="utf-8")
    )
    assert saved["basis"].startswith("정지 화질 기준")


# --- 판 조합·품질 설정 판 -----------------------------------------------------------------
def test_variant_combo_merges_settings():
    v = Variant.parse("sp60+tsr100+megalights")
    assert (
        v.name == "sp60+tsr100+megalights"
        and v.screen_percentage == 60
        and not v.is_pure_sp
    )
    assert v.cvars["r.ScreenPercentage"] == "60"
    assert v.cvars["r.TSR.History.ScreenPercentage"] == "100"
    assert not any(
        k.startswith("sg.") for k in v.cvars
    )  # 그룹 명령은 다른 그룹까지 바꿔 개별 cvar 로 줌
    assert v.ini == {"r.MegaLights.EnableForProject": "True"}
    assert Variant.parse("sp60").is_pure_sp and not Variant.parse("tsr100").is_pure_sp


@pytest.mark.parametrize(
    ("name", "match"),
    [
        ("sp60+", "빈 조합"),
        ("+tsr100", "빈 조합"),
        ("sp60+sp60", "중복"),
        ("sp60+sp50", "내부 해상도 판 여러 개"),
        ("smrt4+smrt_low", "충돌"),
        ("sp60+turbo", "모르는 판"),
    ],
)
def test_variant_combo_rejects(name, match):
    with pytest.raises(ConfigError, match=match):
        Variant.parse(name)


def test_no_scalability_group_commands(tmp_path):
    """sg.* 는 GameUserSettings.ini 에 저장돼 다음 실행까지 바뀌므로 판에 쓰지 않고, 명령 조립도 거부"""
    from lb_bench.config import NAMED_VARIANTS

    assert not [
        n
        for n, (_, cv) in NAMED_VARIANTS.items()
        if any(k.startswith("sg.") for k in cv)
    ]
    cmd = apt_command(
        tmp_path / "ue.exe",
        tmp_path / "p.uproject",
        "static",
        (1920, 1080),
        Variant.parse("smrt4+shadow2+sp60"),
    )
    execs = (
        next(c for c in cmd if c.startswith("-ExecCmds=")).split("=", 1)[1].split(",")
    )
    assert (
        "r.Shadow.Virtual.SMRT.RayCountLocal 4" in execs
        and "r.ScreenPercentage 60" in execs
    )
    with pytest.raises(ValueError, match="확장성 그룹"):
        apt_command(
            tmp_path / "ue.exe",
            tmp_path / "p.uproject",
            "static",
            (1920, 1080),
            Variant("x", None, {}, {"sg.ShadowQuality": "2"}),
        )
    mega = apt_command(
        tmp_path / "ue.exe",
        tmp_path / "p.uproject",
        "static",
        (1920, 1080),
        Variant.parse("megalights"),
    )
    assert (
        "-ini:Engine:[/Script/Engine.RendererSettings]:r.MegaLights.EnableForProject=True"
        in mega
    )


def test_megalights_pass_is_read():
    prof = CsvProfile.parse(
        _csv_profile(
            [(30.0, 29.0, 3.0)] * 4, late_col=False, passes=("GPU/MegaLights",)
        )
    )
    assert prof.summary()["passes"] == {"MegaLights": 3.0}


def test_resume_appends_new_variants_to_previous_order(tmp_path):
    r, _ = _runner(tmp_path)
    r.collect(((640, 360),), (Variant.parse("sp100"), Variant.parse("sp50")))
    out = r.collect(((640, 360),), (Variant.parse("sp100+tsr100"),), resume=True)
    assert out["order"] == ["640x360_sp100", "640x360_sp50", "640x360_sp100+tsr100"]
    assert out["ok"] and len(out["runs"]) == 3


def test_report_curve_uses_pure_sp_only_and_pareto(tmp_path):
    rep = _report(tmp_path, variants=("sp100", "sp100", "sp70", "sp70+tsr100", "sp50"))
    res = rep.build(1.0)
    rows = res["table"]["R01"]["640x360"]
    assert [k for k, _ in rep._curve(rows)] == ["sp100", "sp70", "sp50"]
    assert (
        rows["sp70+tsr100"]["screen_percentage"] == 70
        and not rows["sp70+tsr100"]["pure_sp"]
    )
    front = res["pareto"]["R01"]["640x360"]
    assert "sp100#2" not in front and front[0] == "sp50"  # 가장 빠른 판은 늘 앞섬
    for k in front:  # 앞선 판끼리는 서로를 이기지 않음
        assert not any(
            rows[j]["fps"] >= rows[k]["fps"]
            and rows[j]["loss_pct"] < rows[k]["loss_pct"]
            for j in front
            if j != k
        )
    out = rep.write(tmp_path / "res", 1.0)
    assert Path(out["tradeoff"]).stat().st_size > 1000


def test_crop_box_follows_worst_image():
    ref = np.zeros((100, 200, 3), dtype=np.uint8)
    worst = ref.copy()
    worst[60:90, 150:190] = 255
    box = BenchReport._crop_box(ref, worst, 50, 40)
    assert box[0] <= 150 and box[2] >= 190 - 10 and box[1] <= 60 and box[3] >= 90 - 10
    assert BenchReport._crop_box(ref, ref.copy(), 50, 40) == (
        75,
        30,
        125,
        70,
    )  # 같으면 가운데
