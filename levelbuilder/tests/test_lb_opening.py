"""개구부 여닫이 카메라·시퀀스 계획 테스트.

기대값은 계획의 수치(타임라인 10 s, 키 시각, 여유 10 %, 최소 0.3 m, 시야각 90~110°, 사례 20개)와 expect.yaml 의
열림 방위, 도면 리터럴(W4 중심선 x 0, 두께 0.2)이다.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
from lb_bench import opening
from lb_plan import opening_camera as oc
from lb_plan.model import build_model

DT = PIPELINE.parent / "spaces" / "dt-space"
EXPECT = yaml.safe_load((DT / "expect.yaml").read_text(encoding="utf-8"))
UE_DIR = {"north": (0, -1), "south": (0, 1), "east": (1, 0), "west": (-1, 0)}
EDGE = 0.5 - 0.5 / 1.1  # 여유 10 % 일 때 화면 가장자리(0.0455)


@pytest.fixture(scope="module")
def dt():
    return build_model(DT)


@pytest.fixture(scope="module")
def views(dt):
    return oc.opening_views(dt)


def test_all_faces_fully_visible(views):
    # 계획 검증: 7개 개구부의 두 면 모두 "전체 보임"
    assert sorted(views) == ["D1", "D2", "D3", "N1", "N2", "N3", "N4"]
    for oid, faces in views.items():
        for face, v in faces.items():
            assert v.full, (oid, face, v.reason)
            u0, v0, u1, v1 = v.screen_box
            assert 0 <= u0 < u1 <= 1 and 0 <= v0 < v1 <= 1, (oid, face)
            # 최소 거리: 가로나 세로 한쪽이 여유 10 % 가장자리에 닿는다
            assert min(u0, v0) == pytest.approx(EDGE, abs=2e-3), (oid, face)
            assert v.fov == 90.0


def test_pull_face_on_open_side(dt, views):
    # pull 면 카메라는 열려 나가는 방위 쪽(문 open_side, 창 window_out_side), push 면은 반대쪽에 선다
    sides = {**EXPECT["open_side"], **EXPECT["window_out_side"]}
    for oid, side in sides.items():
        v = views[oid]["pull"]
        box = v.box_ue
        center = ((box[0] + box[3]) / 2, (box[1] + box[4]) / 2)
        dx, dy = UE_DIR[side]
        assert (v.eye_ue[0] - center[0]) * dx + (v.eye_ue[1] - center[1]) * dy > 0, oid
        back = views[oid]["push"]
        assert (back.eye_ue[0] - center[0]) * dx + (
            back.eye_ue[1] - center[1]
        ) * dy < 0, oid


def test_pull_face_keeps_gap(dt, views):
    # 열린 부품(상자)이 pull 카메라 앞 0.3 m 보다 가깝지 않다
    for oid, faces in views.items():
        v = faces["pull"]
        b = v.box_ue
        d = oc.open_direction_ue(dt, dt.units[oid])
        nearest = max(
            (x - (b[0] + b[3]) / 2) * d[0] + (y - (b[1] + b[4]) / 2) * d[1]
            for x in (b[0], b[3])
            for y in (b[1], b[4])
        )
        assert v.distance_cm - nearest >= 30.0 - 1e-6, oid


def test_swept_box_includes_open_leaf(dt):
    # 문짝(0.75 m)이 90° 열려 쓸고 지나가는 영역까지 상자에 든다: D1 은 북쪽(UE −y)으로 0.75 m 가까이 나간다
    box = oc.swept_box(dt, dt.units["D1"])
    wall_y = -701.5  # W5 중심선 y 7.015 m
    assert wall_y - box[1] > 70.0


def test_outside_clearance_uses_outer_face(dt):
    # W4 는 중심선 x 0, 두께 0.2 → 바깥면 x −0.1. 벽 속(x −0.05)은 거부, 바깥면에서 0.12 m 넘게 떨어지면 통과
    assert oc.outside_clearance(dt, (-0.05, 5.0, 1.5))
    assert oc.outside_clearance(dt, (-0.2, 5.0, 1.5))  # 바깥면에서 0.10 m
    assert oc.outside_clearance(dt, (-0.5, 5.0, 1.5)) == []
    assert oc.footprint(dt) == pytest.approx((-0.1, -0.1, 9.63, 10.05))


def test_space_limit_widens_fov(dt):
    # 좁은 시야각(20°)을 원하면 방 안 카메라는 벽 앞 여유까지만 물리고 시야각을 넓힌다(최대 110°)
    v = oc.face_view(dt, dt.units["D1"], "pull", fov=20.0)
    assert v.room == "R01"
    assert 20.0 < v.fov <= oc.MAX_FOV_DEG
    assert v.full, v.reason
    eye_m = (v.eye_ue[0] / 100, -v.eye_ue[1] / 100)
    assert 9.97 - eye_m[1] == pytest.approx(
        0.12, abs=0.03
    )  # R01 북쪽 벽 앞 여유 반경 근처


def test_timeline_literals():
    # 한 주기 10 s: 예열 3 → 닫힘 1 → 여는 중 2 → 열림 1 → 닫는 중 2 → 끝 닫힘 1(면 공통, 두 카메라가 같은 순간을 찍음)
    keys, markers, frames = opening.timeline()
    assert keys == [
        [3.0, 0.0],
        [4.0, 0.0],
        [6.0, 1.0],
        [7.0, 1.0],
        [9.0, 0.0],
        [10.0, 0.0],
    ]
    assert opening.TOTAL_S == 10.0
    assert markers == [
        ["warmup", 0.0],
        ["closed", 3.0],
        ["opening", 4.0],
        ["open", 6.0],
        ["closing", 7.0],
        ["closed_end", 9.0],
    ]
    assert frames == {
        "closed": 3.5,
        "opening": 5.0,
        "open": 6.5,
        "closing": 8.0,
        "closed_end": 9.5,
    }


@pytest.fixture(scope="module")
def bench_plan(dt):
    from lb_bench.config import BenchConfig
    from lb_bench.plan import BenchPlan

    return BenchPlan.from_model(dt, BenchConfig.load(DT)).to_json()


def test_bench_plan_has_openings(dt, bench_plan):
    plan = bench_plan
    assert sorted(plan["openings"]) == sorted(dt.units)
    d1 = plan["openings"]["D1"]
    assert "sequence" not in d1  # 시퀀스는 사례마다
    assert d1["target_tag"] == "Space.Elem:D1"
    assert set(d1["faces"]) == {"push", "pull"}
    assert "cut_s" not in d1  # 카메라 컷은 push 하나(시퀀스 만들기)
    assert d1["total_s"] == 10.0
    assert d1["frames_s"]["closed_end"] == 9.5
    # 판정 기준: 움직임 > 10/255(화면), 자세 복귀 ≤ 0.1 cm·0.1°, 사례 부품 열림 ≥ 1 cm 또는 ≥ 1°, 한 주기
    assert d1["moved_min"] == 10.0
    assert "return_max" not in d1  # 화소 복귀는 합격 판정에서 뺌(참고값)
    assert (d1["pose_cycles"], d1["pose_tol_cm"], d1["pose_tol_deg"]) == (1, 0.1, 0.1)
    assert (d1["pose_open_min_cm"], d1["pose_open_min_deg"]) == (1.0, 1.0)
    assert d1["cases"]["All"]["parts"] == [
        "Left",
        "Right",
    ]  # 실행기가 움직이는 부품 전체로 읽음
    assert all(r["markers"][0] == ["warmup", 0.0] for r in plan["rooms"].values())


def test_opening_cases_dt_space(bench_plan):
    # 움직이는 부품마다 하나 + 둘 이상이면 All(N1 은 창짝 하나라 All 하나): 20개
    cases = {oid: list(op["cases"]) for oid, op in bench_plan["openings"].items()}
    assert cases == {
        "D1": ["Left", "Right", "All"],
        "D2": ["Left", "Right", "All"],
        "D3": ["Left", "Right", "All"],
        "N1": ["All"],
        "N2": ["Bottom_Left", "Bottom_Right", "Top_Right", "All"],
        "N3": ["Top_Left", "Top_Right", "All"],
        "N4": ["Top_Left", "Top_Right", "All"],
    }
    assert sum(len(c) for c in cases.values()) == 20


def test_case_sequences_and_parts(bench_plan):
    ops = bench_plan["openings"]
    leaf = ops["D1"]["cases"]["Left"]
    assert (
        leaf["sequence"] == "/Game/Spaces/DtSpace/Bench/LS_DtSpace_Bench_Open_D1_Left"
    )
    assert leaf["target_part"] == "Left"
    both = ops["D1"]["cases"]["All"]
    assert both["sequence"] == "/Game/Spaces/DtSpace/Bench/LS_DtSpace_Bench_Open_D1_All"
    assert both["target_part"] == ""  # 개구부 전체
    assert both["parts"] == ["Left", "Right"]
    assert ops["N3"]["cases"]["Top_Right"]["sequence"].endswith(
        "_Bench_Open_N3_Top_Right"
    )
    assert ops["N1"]["cases"]["All"]["parts"] == ["Bottom"]
    paths = [c["sequence"] for op in ops.values() for c in op["cases"].values()]
    assert len(set(paths)) == len(paths) == 20


def test_judge_box_inside_screen_box(bench_plan):
    # 판정 상자: 화면 안, 그 면 전체 상자 투영 안
    for oid, op in bench_plan["openings"].items():
        for name, case in op["cases"].items():
            assert set(case["judge_box"]) == {"push", "pull"}, (oid, name)
            for face, jb in case["judge_box"].items():
                sb = op["faces"][face]["screen_box"]
                assert 0 <= jb[0] < jb[2] <= 1 and 0 <= jb[1] < jb[3] <= 1, (
                    oid,
                    name,
                    face,
                )
                assert sb[0] <= jb[0] and sb[1] <= jb[1], (oid, name, face)
                assert jb[2] <= sb[2] and jb[3] <= sb[3], (oid, name, face)


def test_judge_box_drops_fixed_frame(bench_plan):
    # N1 위걸이 창짝은 아래 칸: 창 전체(위 고정 칸 포함) 상자보다 위쪽이 확 줄어든다(N1 이 8.8 로 실패한 원인)
    op = bench_plan["openings"]["N1"]
    for face in ("push", "pull"):
        jb = op["cases"]["All"]["judge_box"][face]
        sb = op["faces"][face]["screen_box"]
        assert jb[1] - sb[1] > 0.5, face
    # D1 한 짝만 열면 판정 상자는 그 문짝 쪽 화면 절반: push 면은 이름 좌우 = 화면 좌우, pull 면은 반대
    cases = bench_plan["openings"]["D1"]["cases"]
    left, right = cases["Left"]["judge_box"], cases["Right"]["judge_box"]
    assert left["push"][2] == pytest.approx(0.5, abs=1e-3)
    assert right["push"][0] == pytest.approx(0.5, abs=1e-3)
    assert left["pull"][0] == pytest.approx(0.5, abs=1e-3)
    assert right["pull"][2] == pytest.approx(0.5, abs=1e-3)


def test_face_name_rejected(dt):
    with pytest.raises(ValueError, match="미지원"):
        oc.face_view(dt, dt.units["D1"], "open")


def _part(name, kind="Rotate"):
    return SimpleNamespace(name=name, motion={"Type": kind})


def test_opening_cases_rules():
    one = SimpleNamespace(ident="W1", parts=[_part("Frame", "None"), _part("Bottom")])
    assert opening.opening_cases(one) == {"All": ["Bottom"]}
    fixed = SimpleNamespace(ident="W2", parts=[_part("Frame", "None")])
    assert opening.opening_cases(fixed) == {}
    with pytest.raises(ValueError, match="'_' 사용 불가"):
        opening.opening_cases(SimpleNamespace(ident="D_1", parts=[_part("Left")]))
    with pytest.raises(ValueError, match="사용 불가"):
        opening.opening_cases(
            SimpleNamespace(ident="D9", parts=[_part("Left-1"), _part("Right")])
        )
