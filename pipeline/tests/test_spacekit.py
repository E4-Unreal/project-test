"""spacekit 테스트: 기대값은 spaces/<id>/expect.yaml(평면도·YAML 주석에서 손으로 옮긴 독립 기준)"""

import sys
from pathlib import Path

import pytest
import yaml

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
from spacekit import coords, floorplan, parts
from spacekit.model import build_model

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
        p.label for p in model.placements if p.kind == "window_sash"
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
