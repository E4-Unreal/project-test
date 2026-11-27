"""dtspace_yaml 테스트: 기대값은 YAML 주석·사용자 지시에서 옮긴 독립 기준(모듈 계산을 다시 쓰지 않음)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dtspace_yaml as dy

TOL = 1e-6


@pytest.fixture(scope="module")
def model():
    return dy.build_model(dy.default_yaml_path())


def _wall_span(model, wall_id, axis):
    w = model.walls[wall_id]
    a, b = w.point(0)[axis], w.point(w.length)[axis]
    return min(a, b), max(a, b)


@pytest.mark.parametrize(
    ("wall_id", "axis", "span"),
    [
        ("W1", 0, (-0.1, 9.63)),  # L자 양끝: W4 두께 절반·W2 두께 절반
        ("W2", 1, (-0.1, 10.05)),
        ("W3", 0, (-0.1, 9.63)),
        ("W4", 1, (-0.1, 10.05)),
        ("W5", 0, (0.0, 9.59)),  # T자 양끝: 늘리지 않음
    ],
)
def test_wall_extension(model, wall_id, axis, span):
    got = _wall_span(model, wall_id, axis)
    assert got == pytest.approx(span, abs=TOL)


# YAML 주석의 개구부 범위(D1 은 C1 동쪽 면 0.65 부터, 문 폭 1.6)
@pytest.mark.parametrize(
    ("op_id", "axis", "span"),
    [
        ("D1", 0, (0.65, 2.25)),
        ("N1", 1, (7.38, 8.28)),
        ("N2", 1, (4.1, 6.0)),
        ("N3", 0, (1.86, 3.81)),
        ("N4", 0, (5.84, 7.79)),
        ("N5", 0, (2.455, 9.065)),
    ],
)
def test_opening_spans(model, op_id, axis, span):
    o = model.openings[op_id]
    w = model.walls[o.wall]
    a, b = w.point(o.along0)[axis], w.point(o.along1)[axis]
    assert (min(a, b), max(a, b)) == pytest.approx(span, abs=TOL)


def test_room_assignment(model):
    rooms = {i: o.room for i, o in model.openings.items()}
    assert rooms == {
        "D1": "R02",
        "D2": "R01",
        "D3": "R01",
        "N1": "R01",
        "N2": "R02",
        "N3": "R02",
        "N4": "R02",
        "N5": "R02",
    }


def _placement(model, label):
    hits = [p for p in model.placements if p.label == label]
    assert len(hits) == 1, label
    return hits[0]


def test_d1_hinges_at_frame_inner_face(model):
    # 경첩 축 = 문틀 안쪽 면(개구부 끝 0.65·2.25 에서 문틀 50 mm 안쪽), 칸막이 중심선 y 7.015
    left = _placement(model, "Door_D1_LeafL")
    right = _placement(model, "Door_D1_LeafR")
    assert left.location == pytest.approx((70.0, -701.5, 0.0), abs=1e-3)
    assert right.location == pytest.approx((220.0, -701.5, 0.0), abs=1e-3)
    assert left.movable and right.movable


def test_n2_side_hung_hinge_north(model):
    # N2 위 북쪽 칸(row 1, col 0): 북쪽 경첩 → 피벗은 창 북쪽 끝(y 6.0)에서 틀 50 mm 안쪽
    sash = _placement(model, "Window_N2_Sash_10")
    assert sash.location[1] == pytest.approx(-595.0, abs=1e-3)
    assert sash.location[0] == pytest.approx(0.0, abs=1e-3)
    assert sash.location[2] == pytest.approx((1.06 + 0.55 + 0.025) * 100, abs=1e-3)


def test_floor_part_and_pivot(model):
    floor = _placement(model, "Floor_S1")
    assert floor.location == pytest.approx((-10.0, 10.0, 0.0), abs=1e-3)
    bx = dy.ue_mesh_bounds(model.parts[floor.mesh])
    # 월드 y −1005~10 → 피벗 y 10 기준 로컬 y −1015~0
    assert bx == pytest.approx((0, -1015.0, -20.0, 973.0, 0.0, 0.0), abs=1e-3)


def test_sash_operations_and_counts(model):
    sashes = sorted(p.label for p in model.placements if p.kind == "window_sash")
    assert sashes == [
        "Window_N1_Sash_00",
        "Window_N2_Sash_00",
        "Window_N2_Sash_01",
        "Window_N2_Sash_10",
        "Window_N3_Sash_10",
        "Window_N3_Sash_11",
        "Window_N4_Sash_10",
        "Window_N4_Sash_11",
    ]
    leds = [p for p in model.placements if p.kind == "led"]
    lights = [p for p in model.placements if p.kind == "rect_light"]
    assert len(leds) == len(lights) == 9


def test_sliding_sashes_staggered(model):
    a = _placement(model, "Window_N3_Sash_10")
    b = _placement(model, "Window_N3_Sash_11")
    assert abs(a.location[1] - b.location[1]) == pytest.approx(2.5, abs=1e-3)


def test_wall_boxes_cover_wall_minus_openings(model):
    # 상자 부피 합 = 벽 부피 − 개구부 부피(상자 조립이 빈틈·겹침 없이 맞는지)
    for wid, wall in model.walls.items():
        part = model.parts[f"SM_DT_Wall_{wid}"]
        vol = sum((b.x1 - b.x0) * (b.y1 - b.y0) * (b.z1 - b.z0) for b in part.boxes)
        holes = sum(o.width * o.height for o in model.openings.values() if o.wall == wid)
        assert vol == pytest.approx((wall.length * wall.height - holes) * wall.thickness, rel=1e-9)


def test_folders(model):
    folders = {p.label: p.folder for p in model.placements}
    assert folders["Wall_W1"] == "Structure/Walls"
    assert folders["Door_D2_Frame"] == "R01_MonitoringRoom/Doors/D2"
    assert folders["Window_N5_Frame"] == "R02_TestLab/Windows/N5"
    assert folders["LED_R01_01"] == "R01_MonitoringRoom/Lighting"


def test_frame_colors(model):
    assert dy.SLOT_FRAME_DARK in model.parts["SM_DT_Window_N1_Frame"].slots()
    assert dy.SLOT_FRAME_WHITE in model.parts["SM_DT_Window_N5_Frame"].slots()


def test_yaw_mapping():
    # 원본 북향(+90°) 벽 → 언리얼 −90°, 서향(180°) → 180°
    assert dy.ue_yaw(90.0) == -90.0
    assert dy.ue_yaw(180.0) == 180.0
    assert dy.ue_yaw(-90.0) == 90.0


def test_rejects_bad_schema(tmp_path):
    p = tmp_path / "bad.yaml"
    p.write_text("schema_version: 2\nlevels: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match="schema_version"):
        dy.load_yaml(p)
