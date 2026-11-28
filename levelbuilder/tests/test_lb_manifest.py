"""lb_plan 묶음·문창 단위·동작 설정·조립 명세 테스트(dt-space 와 그 사본).

기대값은 도면·scene 에서 손으로 옮긴 리터럴(개구부 ID, 각도, 이동 거리)과 언리얼 계약 헤더의 예
(FRotator roll +θ = FQuat(X, −θ))다.
"""

import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
from lb_plan import coords, manifest, motion, parts
from lb_plan.model import LOOSE, PACKED, UNIT, build_model

DT = PIPELINE.parent / "spaces" / "dt-space"


def _copy_space(tmp_path, scene_edit=None, plan_edit=None):
    dst = tmp_path / "tmp-space"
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
    (dst / "scene.yaml").write_text(
        yaml.safe_dump(scene, allow_unicode=True), encoding="utf-8"
    )
    return dst


def _opening(plan, oid):
    return next(o for o in plan["levels"][0]["openings"] if o["id"] == oid)


def _set_opening(oid, **values):
    def edit(plan):
        _opening(plan, oid).update(values)

    return edit


@pytest.fixture(scope="module")
def dt():
    return build_model(DT)


def _placement(model, label):
    hits = [p for p in model.placements if p.label == label]
    assert len(hits) == 1, label
    return hits[0]


# --- 언리얼 회전 계산(테스트용 독립 구현: UE FRotator::Quaternion, FQuat 곱) -------------------


def _rotator_quat(pitch, yaw, roll):
    dr = math.radians
    sp, cp = math.sin(dr(pitch) / 2), math.cos(dr(pitch) / 2)
    sy, cy = math.sin(dr(yaw) / 2), math.cos(dr(yaw) / 2)
    sr, cr = math.sin(dr(roll) / 2), math.cos(dr(roll) / 2)
    return (
        cr * sp * sy - sr * cp * cy,
        -cr * sp * cy - sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
        cr * cp * cy + sr * sp * sy,
    )


def _axis_quat(axis, deg):
    n = math.sqrt(sum(a * a for a in axis))
    s, c = math.sin(math.radians(deg) / 2), math.cos(math.radians(deg) / 2)
    return (axis[0] / n * s, axis[1] / n * s, axis[2] / n * s, c)


def _mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _same_rotation(a, b):
    return abs(abs(sum(x * y for x, y in zip(a, b))) - 1.0) < 1e-9


# --- 묶음 --------------------------------------------------------------------------------


def test_bundles_dt_space(dt):
    # 열리는 칸이 있는 개구부 7개(D1~D3, N1~N4)는 unit, 고정창 N5 는 packed, 천장·조명은 loose
    assert sorted(dt.units) == ["D1", "D2", "D3", "N1", "N2", "N3", "N4"]
    n5 = [p for p in dt.placements if p.ident == "N5"]
    assert n5 and all(p.bundle == PACKED for p in n5)
    assert _placement(dt, "Ceiling_S1").bundle == LOOSE
    assert all(
        p.bundle == LOOSE for p in dt.placements if p.kind in ("rect_light", "led")
    )
    assert _placement(dt, "Wall_W1").bundle == PACKED
    assert _placement(dt, "Door_D1_Left_Glass").bundle == UNIT


def test_doors_share_one_blueprint(dt):
    m = manifest.build_manifest(dt, Path("fbx"))
    doors = [b for b in m["Blueprints"] if b["Kind"] == "Door"]
    assert len(doors) == 1
    door_openings = [o for o in m["Openings"] if o["Label"].startswith("Door_")]
    assert [o["Id"] for o in door_openings] == ["D1", "D2", "D3"]
    assert {o["BlueprintName"] for o in door_openings} == {doors[0]["BlueprintName"]}
    assert doors[0]["BlueprintName"].startswith("BP_DtSpace_Door_160x210_")


def test_part_names_and_labels(dt):
    # BP 컴포넌트 이름 = 원래 라벨의 끝, 라벨 = <Door|Window>_<ID>_<컴포넌트>(expect.yaml 기대값과 같은 규칙)
    names = {u.name for u in dt.units["D1"].parts}
    assert names == {"Frame", "Left", "Right", "Left_Glass"}
    assert {u.label for u in dt.units["N3"].parts} >= {
        "Window_N3_Top_Right",
        "Window_N3_Frame_Glass",
    }
    glass = next(u for u in dt.units["D1"].parts if u.name == "Left_Glass")
    assert glass.parent == "Left" and glass.movable and glass.role == "Glass"
    roles = {u.name: u.role for u in dt.units["N2"].parts}
    assert roles == {
        "Frame": "Frame",
        "Frame_Glass": "Glass",
        "Bottom_Right": "Panel",
        "Bottom_Right_Glass": "Glass",
        "Bottom_Left": "Panel",
        "Bottom_Left_Glass": "Glass",
        "Top_Right": "Panel",
        "Top_Right_Glass": "Glass",
    }


def _free_end_compass(p, sign):
    """문짝 자유단(문 단위 로컬 +x·sign)을 열린 자세만큼 돌린 방위(원본)"""
    d = coords.rotate((float(sign), 0.0), -p.yaw)
    return motion.compass(coords.rotate(d, -p.open.yaw))


def test_double_right_door_uses_ifc_left(tmp_path):
    # D1(W5 서→동, 칸막이 y 7.015)을 double-right 로: 남쪽으로 열림. 남쪽을 보고 왼쪽 = 동쪽 → Left 경첩 x 2.20
    m = build_model(
        _copy_space(tmp_path, plan_edit=_set_opening("D1", swing="double-right"))
    )
    left, right = _placement(m, "Door_D1_Left"), _placement(m, "Door_D1_Right")
    assert left.location == pytest.approx((220.0, -701.5, 0.0), abs=1e-3)
    assert right.location == pytest.approx((70.0, -701.5, 0.0), abs=1e-3)
    assert _free_end_compass(left, 1) == "south"
    assert _free_end_compass(right, -1) == "south"
    assert left.open.yaw == -90.0 and right.open.yaw == 90.0
    assert left.mesh.endswith("_DoorPanel_750x2050_Left")
    assert _placement(m, "Door_D1_Left_Glass").attach_to == "Door_D1_Left"


def test_double_left_and_right_share_panel_meshes(tmp_path):
    # 같은 크기 double-left(D1) + double-right(D2) 가 한 공간에 있어도 문짝 메시 이름 충돌 없음(메시 공유)
    m = build_model(
        _copy_space(tmp_path, plan_edit=_set_opening("D2", swing="double-right"))
    )
    a = m.config.asset_name
    meshes = sorted({p.mesh for p in m.placements if p.kind == "door_panel"})
    assert meshes == [
        f"SM_{a}_DoorPanel_750x2050_Left",
        f"SM_{a}_DoorPanel_750x2050_Right",
    ]


def test_window_col0_left_when_outside_is_left_normal(tmp_path):
    # N5(W5 서→동, R02 소속): 바깥(북쪽 R01)이 벽 왼쪽 법선 쪽 → 실내에서 북쪽을 보면 열 0(서쪽)이 Left
    def two_cols(plan):
        _opening(plan, "N5")["panels"] = {
            "cols": [3.305, 3.305],
            "operation": [["top-hung", "fixed"]],
        }

    m = build_model(_copy_space(tmp_path, plan_edit=two_cols))
    labels = {
        p.label for p in m.placements if p.kind == "window_panel" and p.ident == "N5"
    }
    assert labels == {"Window_N5_Left"}


def test_window_panel_name_rules():
    def o(rows, cols):
        return SimpleNamespace(rows=rows, cols=cols)

    def cell(r, c):
        return parts.Cell(r, c, "top-hung", 0, 1, 0, 1)

    assert parts.window_panel_name(o([1.0], [1.0]), cell(0, 0), False) == "Middle"
    tall = o([1.0, 1.0, 1.0], [1.0])
    assert [parts.window_panel_name(tall, cell(r, 0), True) for r in range(3)] == [
        "Bottom",
        "Middle",
        "Top",
    ]
    wide = o([1.0, 1.0], [1.0] * 4)
    assert parts.window_panel_name(wide, cell(0, 0), False) == "Bottom_Col1"
    assert parts.window_panel_name(wide, cell(1, 0), True) == "Top_Col4"
    pair = o([1.0], [1.0, 1.0, 1.0])
    assert [parts.window_panel_name(pair, cell(0, c), True) for c in range(3)] == [
        "Right",
        "Middle",
        "Left",
    ]


def test_unit_relative_transforms_restore_world(dt):
    for u in dt.units.values():
        a = math.radians(u.yaw)
        for x in u.parts:
            if x.parent:
                continue
            p = _placement(dt, x.label)
            wx = (
                u.location[0]
                + x.location[0] * math.cos(a)
                - x.location[1] * math.sin(a)
            )
            wy = (
                u.location[1]
                + x.location[0] * math.sin(a)
                + x.location[1] * math.cos(a)
            )
            wz = u.location[2] + x.location[2]
            assert math.dist((wx, wy, wz), p.location) < 1e-3, x.label
            assert abs(u.yaw + x.yaw - p.yaw) < 1e-6, x.label


def test_contract_motion_matches_old_pose(dt):
    # 옛 방식(액터 회전에 yaw·roll 더하기, 월드 이동)과 계약 동작(닫힘 * FQuat(축, 각도), 로컬 이동)이 같은 자세
    for u in dt.units.values():
        for x in u.parts:
            p = _placement(dt, x.label)
            if p.open is None:
                assert x.motion == {"Type": "None"}
                continue
            if x.motion["Type"] == "Rotate":
                ax = x.motion["Axis"]
                closed = _rotator_quat(0, p.yaw, 0)
                new = _mul(
                    closed,
                    _axis_quat((ax["X"], ax["Y"], ax["Z"]), x.motion["OpenAngleDeg"]),
                )
                old = _rotator_quat(0, p.yaw + p.open.yaw, p.open.roll)
                assert _same_rotation(new, old), x.label
            else:
                off = x.motion["OpenOffsetCm"]
                a = math.radians(p.yaw)
                world = (
                    off["X"] * math.cos(a) - off["Y"] * math.sin(a),
                    off["X"] * math.sin(a) + off["Y"] * math.cos(a),
                    off["Z"],
                )
                assert math.dist(world, p.open.offset) < 1e-3, x.label


def test_contract_roll_example():
    # 계약 헤더의 예: roll +25 는 X 축 −25°
    got = motion.to_contract(motion.Motion(roll=25.0), 90.0)
    assert got == {
        "Type": "Rotate",
        "Axis": {"X": 1.0, "Y": 0.0, "Z": 0.0},
        "OpenAngleDeg": -25.0,
    }
    assert motion.to_contract(None, 0.0) == {"Type": "None"}
    with pytest.raises(ValueError, match="하나만"):
        motion.to_contract(motion.Motion(yaw=10.0, roll=5.0), 0.0)


# --- 동작 설정 ---------------------------------------------------------------------------


def test_opening_defaults_from_scene(tmp_path):
    def scene(s):
        s["opening_defaults"] = {"door_angle": 100, "top_hung_angle": 20}

    m = build_model(_copy_space(tmp_path, scene_edit=scene))
    assert _placement(m, "Door_D1_Left").open.yaw == -100.0
    assert abs(_placement(m, "Window_N1_Bottom").open.roll) == 20.0


def test_opening_overrides(tmp_path, dt):
    base_roll = _placement(dt, "Window_N1_Bottom").open.roll
    edit = _set_opening("N1", open_angle=40, open_to="inside")
    m = build_model(_copy_space(tmp_path, plan_edit=edit))
    roll = _placement(m, "Window_N1_Bottom").open.roll
    assert abs(roll) == 40.0
    assert math.copysign(1, roll) == -math.copysign(1, base_roll)  # 안쪽으로 뒤집힘


def test_open_distance(tmp_path):
    m = build_model(
        _copy_space(tmp_path, plan_edit=_set_opening("N3", open_distance=0.3))
    )
    off = _placement(m, "Window_N3_Top_Right").open.offset
    assert abs(math.hypot(off[0], off[1]) - 30.0) < 1e-6


@pytest.mark.parametrize("oid", ["N3", "N4"])
@pytest.mark.parametrize("label", ["Top_Right", "Top_Left"])
def test_sliding_default_travel_full(dt, oid, label):
    # 위 칸 맑은 폭 0.925 m − 창틀 절반 0.025 m = 0.90 m(끝까지, 상대 창짝의 닫힌 자리)
    off = _placement(dt, f"Window_{oid}_{label}").open.offset
    assert math.hypot(off[0], off[1]) == pytest.approx(90.0, abs=1e-6)
    assert off[2] == 0.0


def test_sliding_without_neighbor_needs_distance(tmp_path):
    def lone(plan):
        _opening(plan, "N3")["panels"]["operation"] = [
            ["fixed", "fixed"],
            ["sliding", "fixed"],
        ]

    with pytest.raises(ValueError, match="이웃 미닫이 칸 없음"):
        build_model(_copy_space(tmp_path, plan_edit=lone))

    def lone_with_distance(plan):
        lone(plan)
        _opening(plan, "N3")["open_distance"] = 0.4

    other = tmp_path / "with-distance"
    other.mkdir()
    m = build_model(_copy_space(other, plan_edit=lone_with_distance))
    off = _placement(m, "Window_N3_Top_Right").open.offset
    assert math.hypot(off[0], off[1]) == pytest.approx(40.0, abs=1e-6)


@pytest.mark.parametrize(
    ("oid", "values", "message"),
    [
        ("D1", {"open_to": "outside"}, "swing"),
        ("D1", {"open_angle": 0}, "0 보다 크고 180 이하"),
        ("N1", {"open_angle": 200}, "0 보다 크고 180 이하"),
        ("N1", {"open_to": "up"}, "inside|outside"),
        ("N3", {"open_distance": -0.1}, "0 보다 큰"),
    ],
)
def test_opening_motion_rejected(tmp_path, oid, values, message):
    with pytest.raises(ValueError, match=message):
        build_model(_copy_space(tmp_path, plan_edit=_set_opening(oid, **values)))


def test_scene_defaults_rejected(tmp_path):
    def scene(s):
        s["opening_defaults"] = {"door_angle": 0}

    with pytest.raises(ValueError, match="opening_defaults.door_angle"):
        build_model(_copy_space(tmp_path, scene_edit=scene))


def test_level_builder_classes(tmp_path, dt):
    def scene(s):
        s["level_builder"] = {"door_parent": "/Script/MyGame.DoorBase"}

    edit = _set_opening("D2", parent="/Script/MyGame.SpecialDoor")
    m = build_model(_copy_space(tmp_path, scene_edit=scene, plan_edit=edit))
    assert m.units["D1"].parent_class == "/Script/MyGame.DoorBase"
    assert m.units["D2"].parent_class == "/Script/MyGame.SpecialDoor"
    assert m.units["N1"].parent_class == ""
    # BP 내용이 달라지면 이름(해시)도 달라진다
    assert m.units["D1"].blueprint != dt.units["D1"].blueprint
    assert m.units["D1"].blueprint != m.units["D2"].blueprint


# --- 조립 명세 ---------------------------------------------------------------------------


def test_manifest_deterministic_and_consistent(dt, tmp_path):
    a = manifest.build_manifest(dt, Path("C:/fbx"))
    b = manifest.build_manifest(build_model(DT), Path("C:/fbx"))
    assert json.dumps(a, ensure_ascii=False) == json.dumps(b, ensure_ascii=False)

    path = manifest.write_manifest(a, tmp_path / "level_manifest.json")
    assert json.loads(path.read_text(encoding="utf-8")) == a

    assert a["SchemaVersion"] == 1 and a["Root"] == "/Game/Spaces/DtSpace"
    meshes = {m["Name"] for m in a["Meshes"]}
    assert all(m["Materials"] == {} for m in a["Meshes"])  # 자리만(lb_build 가 채움)
    for bp in a["Blueprints"]:
        parts = [p["Name"] for p in bp["Parts"]]
        assert {p["ComponentName"] for p in bp["Spec"]["Parts"]} <= set(parts)
        assert all(p["Mesh"] in meshes for p in bp["Parts"])
        for i, p in enumerate(bp["Parts"]):
            assert not p["Parent"] or p["Parent"] in parts[:i]  # 부모가 먼저
    assert all(p["AttachTo"] == "" and p["Mesh"] in meshes for p in a["Packed"])
    lights = [p for p in a["Loose"] if p.get("Light") == "rect"]
    assert len(lights) == 9 and all(p["Mobility"] == "Movable" for p in lights)
    counts = (len(a["Packed"]), len(a["Loose"]), len(a["Openings"]))
    assert counts == (12, 19, 7)
    assert "Space.Elem:D1" in a["Openings"][0]["Tags"]
