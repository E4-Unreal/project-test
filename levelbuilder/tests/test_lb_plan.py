"""lb_plan 테스트: 기대값은 spaces/<id>/expect.yaml(평면도·YAML 주석에서 손으로 옮긴 독립 기준)"""

import sys
from pathlib import Path

import pytest
import yaml

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
from lb_plan import coords, floorplan, motion, parts, scene
from lb_plan.model import build_model

SPACES = PIPELINE.parent / "spaces"
SPACE_DIRS = sorted(p.parent for p in SPACES.glob("*/expect.yaml"))
TOL = 1e-6


@pytest.fixture(scope="module", params=SPACE_DIRS, ids=lambda p: p.name)
def case(request):
    expect = yaml.safe_load((request.param / "expect.yaml").read_text(encoding="utf-8"))
    return build_model(request.param), expect


def _axis(name: str) -> int:
    return {"x": 0, "y": 1, "z": 2}[name]


def _placement(model, label):
    hits = [p for p in model.placements if p.label == label]
    assert len(hits) == 1, label
    return hits[0]


def test_wall_extension(case):
    model, expect = case
    for wid, e in expect["wall_spans_m"].items():
        w, ax = model.walls[wid], _axis(e["axis"])
        a, b = w.point(0)[ax], w.point(w.length)[ax]
        assert (min(a, b), max(a, b)) == pytest.approx(tuple(e["span"]), abs=TOL), wid


def test_opening_spans(case):
    model, expect = case
    for oid, e in expect["opening_spans_m"].items():
        o = model.openings[oid]
        w, ax = model.walls[o.wall], _axis(e["axis"])
        a, b = w.point(o.along0)[ax], w.point(o.along1)[ax]
        assert (min(a, b), max(a, b)) == pytest.approx(tuple(e["span"]), abs=TOL), oid


def test_room_assignment(case):
    model, expect = case
    assert {i: o.room for i, o in model.openings.items()} == expect["opening_rooms"]


def test_pivots(case):
    model, expect = case
    for label, src in expect["pivots_m"].items():
        assert _placement(model, label).location == pytest.approx(
            coords.to_ue(*src), abs=1e-3
        ), label
    for label in expect.get("movable", []):
        assert _placement(model, label).movable, label


def test_floor_part_and_pivot(case):
    model, expect = case
    e = expect["floor"]
    floor = _placement(model, e["label"])
    assert floor.location == pytest.approx(coords.to_ue(*e["location_m"]), abs=1e-3)
    assert parts.ue_mesh_bounds(model.parts[floor.mesh]) == pytest.approx(
        tuple(e["mesh_bounds_ue_cm"]), abs=1e-3
    )


def test_sash_and_light_counts(case):
    model, expect = case
    assert sorted(
        p.label for p in model.placements if p.kind == "window_panel"
    ) == sorted(expect["sashes"])
    leds = [p for p in model.placements if p.kind == "led"]
    lights = [p for p in model.placements if p.kind == "rect_light"]
    assert len(leds) == len(lights) == expect["led_count"]


def test_sliding_sashes_staggered(case):
    model, expect = case
    for a, b, gap in expect.get("sliding_pairs_m", []):
        pa, pb = _placement(model, a), _placement(model, b)
        # 벽 법선 방향 차(언리얼 좌표라 법선 y 반전)
        nx, ny = model.walls[model.openings[pa.ident].wall].left_normal
        d = (pa.location[0] - pb.location[0]) * nx - (
            pa.location[1] - pb.location[1]
        ) * ny
        assert abs(d) == pytest.approx(gap * 100, abs=1e-3)


def _cell_at(model, p):
    """배치 피벗이 놓인 칸(이름 파싱 없이 칸 피벗 위치로 찾음)"""
    o = model.openings[p.ident]
    wall = model.walls[o.wall]
    found = []
    for c in parts.window_cells(o):
        if c.op == "fixed":
            continue
        px, py, pz = parts.sash_pivot(o, c)
        x, y = wall.point(o.along0 + px, py)
        if coords.to_ue(x, y, o.sill + pz) == pytest.approx(p.location, abs=1e-3):
            found.append(c)
    assert len(found) == 1, (p.label, found)
    return found[0]


def _sash_x_range(model, label: str, opened: bool) -> tuple[float, float]:
    """창짝 X 범위(m, 창틀 로컬: 개구부 시작 0). opened 면 열린 이동을 더함"""
    p = _placement(model, label)
    o = model.openings[p.ident]
    cell = _cell_at(model, p)
    px = parts.sash_pivot(o, cell)[0]
    boxes = parts.sash_boxes(o, cell, "sash")
    x0 = px + min(b.x0 for b in boxes)
    x1 = px + max(b.x1 for b in boxes)
    if opened:
        # 언리얼 이동(cm, y 반전) → 벽 진행 방향 m
        dx, dy = model.walls[o.wall].direction
        off = p.open.offset
        shift = (off[0] * dx - off[1] * dy) / 100
        x0, x1 = x0 + shift, x1 + shift
    return x0, x1


def test_sliding_sashes_open_to_the_end(case):
    # 끝까지 연 창짝: 창틀 안쪽 [WIN_FRAME, 폭 − WIN_FRAME] 안이고, 자리는 상대 창짝의 닫힌 자리
    model, expect = case
    for a, b, _gap in expect.get("sliding_pairs_m", []):
        width = model.openings[_placement(model, a).ident].width
        for moved, other in ((a, b), (b, a)):
            x0, x1 = _sash_x_range(model, moved, opened=True)
            assert x0 >= parts.WIN_FRAME - TOL, moved
            assert x1 <= width - parts.WIN_FRAME + TOL, moved
            assert (x0, x1) == pytest.approx(
                _sash_x_range(model, other, opened=False), abs=TOL
            ), moved


def test_wall_boxes_cover_wall_minus_openings(case):
    # 상자 부피 합 = 벽 부피 − 개구부 부피(상자 조립이 빈틈·겹침 없이 맞는지)
    model, _ = case
    for wid, wall in model.walls.items():
        part = model.parts[_placement(model, f"Wall_{wid}").mesh]
        vol = sum((b.x1 - b.x0) * (b.y1 - b.y0) * (b.z1 - b.z0) for b in part.boxes)
        holes = sum(
            o.width * o.height for o in model.openings.values() if o.wall == wid
        )
        assert vol == pytest.approx(
            (wall.length * wall.height - holes) * wall.thickness, rel=1e-9
        )


def test_folders(case):
    model, expect = case
    folders = {p.label: p.folder for p in model.placements}
    for label, folder in expect["folders"].items():
        assert folders[label] == folder, label


def test_frame_colors(case):
    model, expect = case
    for oid, slot in expect["frame_slots"].items():
        assert (
            slot in model.parts[_placement(model, f"Window_{oid}_Frame").mesh].slots()
        ), oid


def test_yaw_mapping():
    # 원본 북향(+90°) 벽 → 언리얼 −90°, 서향(180°) → 180°
    assert coords.ue_yaw(90.0) == -90.0
    assert coords.ue_yaw(180.0) == 180.0
    assert coords.ue_yaw(-90.0) == 90.0


def test_rejects_bad_schema(tmp_path):
    p = tmp_path / "bad.yaml"
    p.write_text("schema_version: 2\nlevels: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match="schema_version"):
        floorplan.load_floorplan(p)


# --- 공간별 값 분리(scene.yaml) ---------------------------------------------------------
DT = SPACES / "dt-space"


def _copy_space(tmp_path, name="tmp-space", scene_edit=None, plan_edit=None):
    """dt-space 사본(scene·floorplan 을 고쳐서) → 공간 폴더"""
    dst = tmp_path / name
    dst.mkdir()
    plan = yaml.safe_load((DT / "floorplan.yaml").read_text(encoding="utf-8"))
    scene = yaml.safe_load((DT / "scene.yaml").read_text(encoding="utf-8"))
    if plan_edit:
        plan_edit(plan)
    if scene_edit:
        scene_edit(scene)
    (dst / "floorplan.yaml").write_text(
        yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8"
    )
    if scene is not None:
        (dst / "scene.yaml").write_text(
            yaml.safe_dump(scene, allow_unicode=True), encoding="utf-8"
        )
    return dst


def test_boundary_walls_from_outline():
    # 지금 배정(옛 ROOM_BOUNDARY_WALLS) + 칸막이 W5 는 두 방 모두의 경계
    model = build_model(DT)
    got = floorplan.boundary_walls(model.rooms, model.walls)
    assert got == {"R01": ("W2", "W3", "W4", "W5"), "R02": ("W1", "W2", "W4", "W5")}


def test_opening_rooms_required_between_rooms(tmp_path):
    def drop_d1(scene):
        scene["opening_rooms"].pop("D1")

    with pytest.raises(ValueError, match="D1.*두 방 사이 벽 W5"):
        build_model(_copy_space(tmp_path, scene_edit=drop_d1))


def test_opening_rooms_unknown_opening(tmp_path):
    def add_bad(scene):
        scene["opening_rooms"]["X9"] = "R01"

    with pytest.raises(ValueError, match="X9"):
        build_model(_copy_space(tmp_path, scene_edit=add_bad))


def test_rejects_non_rectangular_room(tmp_path):
    def l_shape(plan):
        plan["levels"][0]["spaces"][0]["outline"] = [
            [0.1, 7.04],
            [9.55, 7.04],
            [9.55, 9.97],
            [5, 9.97],
            [5, 8],
            [0.1, 8],
        ]

    with pytest.raises(ValueError, match="직사각형 방만 지원"):
        build_model(_copy_space(tmp_path, plan_edit=l_shape))


def test_scene_rejects_unknown_key():
    with pytest.raises(ValueError, match="모르는 키"):
        scene.parse_scene("x", {"schema_version": 1, "lightz": {}})


def test_scene_bench_passes_raw_dict():
    """bench: 는 원문 그대로 넘기고 검증은 lb_bench.config"""
    raw = {"variants": ["sp100"], "rooms": {"R01": {"cameras": []}}}
    assert scene.parse_scene("x", {"schema_version": 1, "bench": raw}).bench == raw
    assert scene.parse_scene("x", {"schema_version": 1}).bench == {}
    with pytest.raises(TypeError, match="bench 는 매핑"):
        scene.parse_scene("x", {"schema_version": 1, "bench": [1]})


def test_scene_lights_need_size():
    doc = {"schema_version": 1, "rooms": {"R01": {"lights": {"grid": [1, 1]}}}}
    with pytest.raises(ValueError, match="lights.size"):
        scene.parse_scene("x", doc)


def test_asset_name_from_id():
    assert scene.asset_name_from_id("lab-room") == "LabRoom"
    assert scene.asset_name_from_id("office_3f") == "Office3f"


def test_scene_values_in_names_and_tags():
    model = build_model(DT)
    asset = yaml.safe_load((DT / "scene.yaml").read_text(encoding="utf-8"))[
        "asset_name"
    ]
    assert all(name.startswith(f"SM_{asset}_") for name in model.parts)
    assert model.config.sun_lux == 10000 and model.config.indoor_ev100 == 9.5


def test_generic_defaults_without_captures_and_folders(tmp_path):
    # 범용성: captures·rooms.folder 를 지운 사본은 자동 시점과 <id>_<이름> 폴더
    def strip(scene):
        scene.pop("captures")
        scene.pop("asset_name")
        for rc in scene["rooms"].values():
            rc.pop("folder")

    model = build_model(_copy_space(tmp_path, scene_edit=strip))
    assert model.room_folders == {"R01": "R01_모니터링룸", "R02": "R02_실증실험실"}
    assert [c.name for c in model.captures] == [
        "R01_interior",
        "R02_interior",
        "top",
        "open_preview",
    ]
    assert model.config.asset_name == "TmpSpace"
    for c in model.captures:
        if c.kind == "view":
            r = model.rooms[c.name.split("_")[0]] if not c.open else None
            if r:
                assert r.x0 < c.eye[0] < r.x1 and r.y0 < c.eye[1] < r.y1


def test_generic_without_scene_file(tmp_path):
    # scene.yaml 이 아예 없으면 외벽·조명 없음, 두 방 사이 개구부는 opening_rooms 없이 오류
    with pytest.raises(ValueError, match="opening_rooms"):
        build_model(_no_scene(tmp_path))


def _no_scene(tmp_path):
    dst = tmp_path / "bare-space"
    dst.mkdir()
    (dst / "floorplan.yaml").write_bytes((DT / "floorplan.yaml").read_bytes())
    return dst


def test_two_door_sizes_do_not_collide(tmp_path):
    def resize_d3(plan):
        for o in plan["levels"][0]["openings"]:
            if o["id"] == "D3":
                o["width"] = 1.8

    model = build_model(_copy_space(tmp_path, plan_edit=resize_d3))
    leaves = sorted({p.mesh for p in model.placements if p.kind == "door_panel"})
    # 문짝 폭 = (개구부 폭 − 문틀 2×0.05)/2, 높이 = 2.1 − 0.05
    a = model.config.asset_name
    assert leaves == [
        f"SM_{a}_DoorPanel_750x2050_Left",
        f"SM_{a}_DoorPanel_750x2050_Right",
        f"SM_{a}_DoorPanel_850x2050_Left",
        f"SM_{a}_DoorPanel_850x2050_Right",
    ]


# --- 기록(survey) ↔ 도면 대조: 환산을 다시 구현하지 않고 손으로 옮긴 몇 값만 ---------------------
def test_survey_matches_floorplan():
    survey = yaml.safe_load(
        (DT / "survey" / "measurements.yaml").read_text(encoding="utf-8")
    )
    m = {e["id"]: e for e in survey["measurements"]}
    model = build_model(DT)
    r01, r02 = model.rooms["R01"], model.rooms["R02"]
    assert r01.x1 - r01.x0 == pytest.approx(m["R01_inner_w"]["value"], abs=TOL)
    assert r01.y1 - r01.y0 == pytest.approx(m["R01_inner_d"]["value"], abs=TOL)
    assert r02.x1 - r02.x0 == pytest.approx(m["R02_inner_w"]["value"], abs=TOL)
    assert r02.y1 - r02.y0 == pytest.approx(m["R02_inner_d"]["value"], abs=TOL)
    assert m["ceiling_height"]["unit"] == "cm"
    assert r01.ceiling == pytest.approx(m["ceiling_height"]["value"] / 100, abs=TOL)
    assert m["partition_thickness"]["unit"] == "cm"
    assert model.walls["W5"].thickness == pytest.approx(
        m["partition_thickness"]["value"] / 100, abs=TOL
    )
    d1 = model.openings["D1"]
    assert model.walls["W5"].point(d1.along0)[0] == pytest.approx(
        m["D1_start_x"]["value"], abs=TOL
    )


# --- 문·창 열림 방향 ------------------------------------------------------------------
def test_door_open_side(case):
    # 문짝 자유단 벡터(Left 는 문 로컬 +x, Right 는 반대)를 열린 자세만큼 돌린 방위. 언리얼 yaw 는 원본 반시계의 반대 부호
    model, expect = case
    for oid, side in expect.get("open_side", {}).items():
        for leaf, sign in (("Left", 1), ("Right", -1)):
            p = _placement(model, f"Door_{oid}_{leaf}")
            d = coords.rotate((1.0, 0.0), -p.yaw)  # 문 단위 로컬 +x(원본)
            free = coords.rotate((d[0] * sign, d[1] * sign), -p.open.yaw)
            assert motion.compass(free) == side, f"{oid} {leaf}"


def test_d1_leaf_yaw():
    # 계획 기준값: D1 은 Left −90, Right +90(언리얼)
    model = build_model(DT)
    assert _placement(model, "Door_D1_Left").open.yaw == -90.0
    assert _placement(model, "Door_D1_Right").open.yaw == 90.0


def test_window_top_hung_out_side(case):
    # 언리얼 +roll 이면 창짝 아래 가장자리가 원본 왼쪽 법선 쪽(FRotationMatrix: 로컬 +Z → +Y, FBX 로컬 y 반전)
    model, expect = case
    for oid, side in expect.get("window_out_side", {}).items():
        nx, ny = model.walls[model.openings[oid].wall].left_normal
        sashes = [
            p
            for p in model.placements
            if p.kind == "window_panel" and p.ident == oid and p.open.roll
        ]
        assert sashes, oid
        for p in sashes:
            s = 1 if p.open.roll > 0 else -1
            assert motion.compass((nx * s, ny * s)) == side, p.label


def test_single_swing_rejected(tmp_path):
    def single(plan):
        plan["levels"][0]["openings"][0]["swing"] = "left"

    with pytest.raises(ValueError, match="쌍여닫이만 지원"):
        build_model(_copy_space(tmp_path, plan_edit=single))


# --- Nanite·유리 분리 -----------------------------------------------------------------
def test_glass_split(case):
    model, expect = case
    by_label = {p.label: p for p in model.placements}
    for label in expect.get("glass_bodies", []):
        body, glass = by_label[label], by_label.get(f"{label}_Glass")
        assert glass is not None, label
        assert glass.attach_to == label and glass.mesh == f"{body.mesh}_Glass"
        assert glass.location == body.location and glass.yaw == body.yaw
        assert glass.movable == body.movable and glass.open is None
        assert model.parts[body.mesh].nanite and not model.parts[glass.mesh].nanite
        assert parts.SLOT_GLASS not in model.parts[body.mesh].slots()
        assert model.parts[glass.mesh].slots() == [parts.SLOT_GLASS]
    for label in expect.get("no_glass", []):
        assert f"{label}_Glass" not in by_label, label


def test_nanite_only_without_glass(case):
    model, _ = case
    for part in model.parts.values():
        assert part.nanite == (parts.SLOT_GLASS not in part.slots()), part.name


# --- 막힌 천장·토글 그룹 ---------------------------------------------------------------
def test_ceiling_is_closed_box(case):
    model, _ = case
    for p in model.placements:
        if p.kind != "ceiling":
            continue
        part = model.parts[p.mesh]
        for b in part.boxes:
            assert (b.x1 - b.x0) * (b.y1 - b.y0) * (b.z1 - b.z0) > 0, part.name
        bounds = part.bounds()
        assert (bounds[2], bounds[5]) == pytest.approx(
            (0.0, parts.CEILING_THICKNESS)
        ), part.name
    assert not hasattr(parts.Box, "plane_down")


def test_one_ceiling_per_slab_covers_floor(case):
    # 천장은 슬래브마다 판 하나, 평면 범위는 바닥과 같음(칸막이 위 틈·외벽 위 단차 없음)
    model, _ = case
    floors = {p.ident: p for p in model.placements if p.kind == "floor"}
    ceilings = {p.ident: p for p in model.placements if p.kind == "ceiling"}
    assert set(ceilings) == set(floors)
    for sid, c in ceilings.items():
        f = floors[sid]
        assert c.location[:2] == pytest.approx(f.location[:2], abs=TOL), sid
        cb, fb = model.parts[c.mesh].bounds(), model.parts[f.mesh].bounds()
        assert (cb[0], cb[1], cb[3], cb[4]) == pytest.approx(
            (fb[0], fb[1], fb[3], fb[4]), abs=TOL
        ), sid


def test_rejects_mixed_ceiling_heights(tmp_path):
    def mixed(plan):
        plan["levels"][0]["spaces"][0]["ceiling_height"] = 2.6

    with pytest.raises(ValueError, match="방 천장고가 달라"):
        build_model(_copy_space(tmp_path, plan_edit=mixed))


def test_box_rejects_flat():
    with pytest.raises(ValueError, match="상자 크기"):
        parts.Box(0, 0, 0, 1, 1, 0, parts.SLOT_CEILING)


def test_group_assignment(case):
    model, expect = case
    want = expect["groups"]
    ceilings = sorted(p.label for p in model.placements if "ceiling" in p.groups)
    assert ceilings == sorted(want["ceiling"])
    devices = [p for p in model.placements if "ceiling_devices" in p.groups]
    assert len(devices) == want["ceiling_devices_count"]
    assert {p.kind for p in devices} == {"led", "rect_light"}
    for p in model.placements:
        if p.kind not in ("ceiling", "led", "rect_light") and not p.attach_to:
            assert p.groups == (), p.label


def test_glass_inherits_body_groups():
    from lb_plan.model import Placement, _split_glass

    glass = parts.Box(0, 0, 0, 1, 0.01, 1, parts.SLOT_GLASS)
    body = parts.Box(0, 0, 0, 1, 0.1, 0.1, parts.SLOT_LED_HOUSING)
    part = parts.PartMesh("SM_X_Dev", "led", (body, glass), "none")
    p = Placement(
        "Dev_01",
        "R1",
        "led",
        "SM_X_Dev",
        (0, 0, 0),
        0.0,
        "L",
        groups=("ceiling_devices",),
    )
    _, placements = _split_glass({part.name: part}, [p])
    g = [q for q in placements if q.label == "Dev_01_Glass"]
    assert len(g) == 1 and g[0].groups == ("ceiling_devices",)


def test_scene_capture_hide():
    cfg = scene.parse_scene(
        "x-space",
        {
            "schema_version": 1,
            "captures": [
                {"name": "t", "kind": "top", "hide": ["ceiling", "ceiling_devices"]},
                {"name": "c", "kind": "top"},
            ],
        },
    )
    assert [c.hide for c in cfg.captures] == [("ceiling", "ceiling_devices"), ()]


@pytest.mark.parametrize("hide", [["roof"], "ceiling"])
def test_scene_capture_hide_rejects(hide):
    doc = {
        "schema_version": 1,
        "captures": [{"name": "t", "kind": "top", "hide": hide}],
    }
    with pytest.raises((ValueError, TypeError), match="hide"):
        scene.parse_scene("x-space", doc)


def test_auto_top_hides_ceiling_only(tmp_path):
    model = build_model(_copy_space(tmp_path, scene_edit=lambda s: s.pop("captures")))
    tops = [c for c in model.captures if c.kind == "top"]
    assert [c.hide for c in tops] == [("ceiling",)]


def test_dt_space_top_views(case):
    model, _ = case
    hides = {c.name: c.hide for c in model.captures if c.kind == "top"}
    if model.config.space_id == "dt-space":
        assert hides == {
            "top": ("ceiling",),
            "top_bare": ("ceiling", "ceiling_devices"),
            "top_closed": (),
        }


# --- 카메라 여유 공간(벽 투과 방지) ---------------------------------------------------------
from lb_plan import camera


def test_capture_too_close_to_column_rejected(tmp_path):
    # 예전 R02_interior 눈(기둥 C4 서쪽 면에서 3 cm)은 near clip 10 cm 보다 가까워 돌리면 기둥 너머가 보였음
    def old_eye(scene):
        scene["captures"][0]["eye"] = [9.2, 0.4, 1.7]

    with pytest.raises(ValueError, match="기둥 C4까지 0.030 m < 0.120 m"):
        build_model(_copy_space(tmp_path, scene_edit=old_eye))


@pytest.mark.parametrize(
    ("eye", "what"),
    [
        ([0.15, 3.0, 1.7], "서쪽 벽"),  # R02 서쪽 안면 x 0.1 에서 5 cm
        ([5.0, 3.0, 2.75], "천장"),  # 천장고 2.8 에서 5 cm
        ([5.0, 3.0, 0.05], "바닥"),
        ([5.0, 7.015, 1.7], "어느 방 안에도 없음"),  # 칸막이 W5 속
    ],
)
def test_capture_clearance_cases(tmp_path, eye, what):
    def put(scene):
        scene["captures"][0]["eye"] = eye

    with pytest.raises(ValueError, match=what):
        build_model(_copy_space(tmp_path, scene_edit=put))


def test_cctv_body_fits_wall_mount():
    # 참고 CCTV(C500): 돔 반지름 + 카메라별 near clip + 여유 < 벽면~회전축 거리면 벽에 붙여도 투과 없음
    assert camera.CCTV_C500.radius == pytest.approx(0.084)
    assert camera.CCTV_C500.radius < camera.CCTV_C500_MOUNT
    assert camera.VIEW_CAMERA.radius == pytest.approx(0.12)


def test_dt_space_captures_have_clearance():
    model = build_model(DT)
    for c in model.captures:
        if c.kind == "view":
            assert camera.check_clearance(model, c.name, c.eye) == [], c.name
