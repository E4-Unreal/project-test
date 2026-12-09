"""공간 폴더(floorplan.yaml + scene.yaml) → 부품·배치 목록(SpaceModel)"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import parts as P
from .camera import check_captures, nudge_inward
from .coords import rotate, to_ue, ue_yaw
from .floorplan import (
    Opening,
    Room,
    Wall,
    boundary_walls,
    build_openings,
    build_walls,
    load_floorplan,
    read_rooms,
)
from .groups import CEILING, groups_for
from .motion import Motion, door_open_yaw, outward_sign, sash_open, to_contract
from .scene import Capture, SceneConfig

AUTO_EYE_INSET = 0.4  # 자동 시점: 윤곽 모서리 안쪽 거리(m)
AUTO_EYE_Z = 1.7
AUTO_AT_Z = 0.9
AUTO_OPEN_BACK = 2.5  # 열림 미리보기: 문 중심에서 방 안쪽으로 물러난 거리(m)
PACKED, UNIT, LOOSE = "packed", "unit", "loose"
OPENING_KINDS = {"door_frame", "door_panel", "window_frame", "window_panel"}
ROLES = {
    "door_frame": "Frame",
    "window_frame": "Frame",
    "door_panel": "Panel",
    "window_panel": "Panel",
}
BP_HASH_LEN = 6


@dataclass(frozen=True)
class Placement:
    """언리얼 레벨에 놓을 액터 하나. 위치는 언리얼 cm, yaw 는 언리얼 도"""

    label: str
    ident: str
    kind: str
    mesh: str | None
    location: tuple[float, float, float]
    yaw: float
    folder: str
    movable: bool = False
    light: dict = field(default_factory=dict)
    open: Motion | None = None  # 열린 자세(닫힌 자세에 더하는 증분), 문짝·창짝(Panel)만
    attach_to: str | None = None  # 붙을 본체 액터 라벨(유리)
    groups: tuple[
        str, ...
    ] = ()  # 토글 그룹(lb_plan/groups.py), 붙은 유리는 본체 것을 물려받음
    bundle: str = PACKED  # packed(PLA) · unit(문·창 BP) · loose(PLA 밖 액터)


@dataclass(frozen=True)
class UnitPart:
    """문·창 BP 의 부품 메시 컴포넌트 하나. 위치·yaw 는 부모(BP 루트 또는 부모 부품) 기준 언리얼 cm·도"""

    name: str  # 컴포넌트 이름 = 원래 배치 라벨의 끝(Left, Top_Right, Frame_Glass)
    label: str  # 원래 배치 라벨(<Door|Window>_<ID>_<name>)
    mesh: str
    location: tuple[float, float, float]
    yaw: float
    parent: str  # 부모 부품 이름, "" 이면 BP 루트
    movable: bool
    role: str  # Frame | Panel | Glass
    motion: dict  # 언리얼 계약 동작(motion.to_contract)


@dataclass(frozen=True)
class Unit:
    """열리는 칸이 있는 개구부 하나 = 문·창 BP 인스턴스. 위치·yaw 는 틀 원점(언리얼)"""

    ident: str
    kind: str  # door | window
    blueprint: str  # BP 이름(같은 내용이면 공유)
    location: tuple[float, float, float]
    yaw: float
    folder: str
    parts: tuple[UnitPart, ...]
    parent_class: str  # 빈 문자열이면 플러그인 설정
    component_class: str


@dataclass(frozen=True)
class SpaceModel:
    """도면에서 만든 부품·배치·벽·개구부·방과 공간 설정"""

    parts: dict[str, P.PartMesh]
    placements: list[Placement]
    walls: dict[str, Wall]
    openings: dict[str, Opening]
    rooms: dict[str, Room]
    config: SceneConfig
    room_folders: dict[str, str]
    captures: tuple[Capture, ...]
    # 기둥 id → (x0, y0, x1, y1, 윗면 z) 원본 m(카메라 여유 검사용)
    columns: dict[str, tuple[float, float, float, float, float]] = field(
        default_factory=dict
    )
    units: dict[str, Unit] = field(default_factory=dict)  # 개구부 id → 문·창 BP 단위


def _add_part(parts: dict[str, P.PartMesh], part: P.PartMesh) -> None:
    old = parts.get(part.name)
    if old is not None and old != part:
        raise ValueError(f"메시 {part.name} 이름 충돌: 같은 이름에 다른 모양")
    parts[part.name] = part


def _place(
    frame_origin, angle: float, local: tuple[float, float, float]
) -> tuple[float, float, float]:
    """틀 원점(원본 xy, z) + 벽 각도로 돌린 로컬 → 원본 좌표"""
    rx, ry = rotate((local[0], local[1]), angle)
    return (frame_origin[0] + rx, frame_origin[1] + ry, frame_origin[2] + local[2])


def _split_glass(
    parts: dict[str, P.PartMesh], placements: list[Placement]
) -> tuple[dict[str, P.PartMesh], list[Placement]]:
    """유리 있는 부품을 본체 + <부품>_Glass 로 나누고, 유리 배치는 같은 피벗·위치로 본체에 붙임"""
    out_parts: dict[str, P.PartMesh] = {}
    glass_of: dict[str, str] = {}
    for name, part in parts.items():
        body, glass = P.split_glass(part)
        out_parts[name] = body
        if glass is not None:
            _add_part(out_parts, glass)
            glass_of[name] = glass.name
    extra = [
        replace(
            p,
            label=f"{p.label}_Glass",
            kind="glass",
            mesh=glass_of[p.mesh],
            light={},
            open=None,  # 본체에 붙어 함께 움직임
            attach_to=p.label,
            groups=p.groups,
        )
        for p in placements
        if p.mesh in glass_of
    ]
    return out_parts, placements + extra


def room_folders(rooms: dict[str, Room], config: SceneConfig) -> dict[str, str]:
    """방 폴더 이름: scene.yaml rooms.<id>.folder, 없으면 <방 id>_<도면 name>"""
    unknown = sorted(set(config.rooms) - set(rooms))
    if unknown:
        raise ValueError(f"scene rooms 읽기 실패: 도면에 없는 방 {unknown}")
    out = {}
    for rid, r in rooms.items():
        rc = config.rooms.get(rid)
        out[rid] = (rc.folder if rc and rc.folder else None) or f"{rid}_{r.name}"
    return out


def auto_captures(
    rooms: dict[str, Room],
    walls: dict[str, Wall],
    openings: dict[str, Opening],
    columns: dict | None = None,
) -> tuple[Capture, ...]:
    """방마다 모서리 시점 + 위 시점(천장 숨김, 장치는 보임) + (문이 있으면) 첫 문의 열림 미리보기.
    모서리 눈이 기둥 등에 너무 가까우면 바라보는 쪽(방 안쪽)으로 옮김(lb_plan/camera.py 여유 반경)"""
    out = []
    for rid, r in rooms.items():
        eye = (r.x1 - AUTO_EYE_INSET, r.y0 + AUTO_EYE_INSET, AUTO_EYE_Z)
        at = (r.x0 + AUTO_EYE_INSET, r.y1 - AUTO_EYE_INSET, AUTO_AT_Z)
        eye = nudge_inward(rooms, columns or {}, eye, at)
        out.append(Capture(name=f"{rid}_interior", eye=eye, at=at))
    out.append(Capture(name="top", kind="top", ev100=11.5, hide=(CEILING,)))
    doors = [o for o in openings.values() if o.kind == "door"]
    if doors:
        o = min(doors, key=lambda d: d.ident)
        w, r = walls[o.wall], rooms[o.room]
        cx, cy = w.point((o.along0 + o.along1) / 2)
        nx, ny = w.left_normal
        side = 1 if (r.center[0] - cx) * nx + (r.center[1] - cy) * ny > 0 else -1
        eye = (
            cx + nx * side * AUTO_OPEN_BACK,
            cy + ny * side * AUTO_OPEN_BACK,
            AUTO_EYE_Z,
        )
        out.append(
            Capture(name="open_preview", eye=eye, at=(cx, cy, 1.1), fov=80, open=True)
        )
    return tuple(out)


def build_model(space_dir: Path) -> SpaceModel:
    """공간 폴더 → 부품·배치·벽·개구부"""
    space_dir = Path(space_dir)
    config = SceneConfig.load(space_dir)
    doc = load_floorplan(space_dir / "floorplan.yaml")
    level = doc["levels"][0]
    default_t = float(doc.get("defaults", {}).get("wall_thickness", 0.1))
    rooms = read_rooms(level)
    walls = build_walls(level, default_t, set(config.exterior_walls))
    boundary = boundary_walls(rooms, walls)
    openings = build_openings(level, walls, rooms, boundary, config.opening_rooms)
    folders = room_folders(rooms, config)
    names = P.AssetNames(config.asset_name)
    parts: dict[str, P.PartMesh] = {}
    placements: list[Placement] = []

    def put(
        label,
        ident,
        kind,
        mesh,
        src,
        angle,
        folder,
        movable=False,
        light=None,
        motion=None,
    ):
        placements.append(
            Placement(
                label,
                ident,
                kind,
                mesh,
                to_ue(*src),
                ue_yaw(angle),
                folder,
                movable,
                light or {},
                motion,
                groups=groups_for(kind),
            )
        )

    for s in level["slabs"]:
        xs = [p[0] for p in s["outline"]]
        ys = [p[1] for p in s["outline"]]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        name = names("Floor", s["id"])
        _add_part(
            parts, P.PartMesh(name, "floor", P.floor_boxes(x1 - x0, y1 - y0), "complex")
        )
        put(
            f"Floor_{s['id']}",
            s["id"],
            "floor",
            name,
            (x0, y0, 0.0),
            0.0,
            "Structure/Floor",
        )

    for wall in walls.values():
        name = names("Wall", wall.ident)
        ops = [o for o in openings.values() if o.wall == wall.ident]
        _add_part(parts, P.PartMesh(name, "wall", P.wall_boxes(wall, ops), "complex"))
        put(
            f"Wall_{wall.ident}",
            wall.ident,
            "wall",
            name,
            (*wall.start, 0.0),
            wall.angle,
            "Structure/Walls",
        )

    columns = {}
    for c in level["columns"]:
        sx, sy = (float(v) for v in c["size"])
        name = names("Column", c["id"])
        h = float(level["height"])
        x0, y0 = float(c["at"][0]), float(c["at"][1])
        columns[c["id"]] = (x0, y0, x0 + sx, y0 + sy, h)
        _add_part(
            parts, P.PartMesh(name, "column", P.column_boxes(sx, sy, h), "complex")
        )
        at = (c["at"][0] + sx / 2, c["at"][1] + sy / 2, 0.0)
        put(f"Column_{c['id']}", c["id"], "column", name, at, 0.0, "Structure/Columns")

    # 천장은 슬래브 외곽과 같은 판 하나(벽·기둥 윗면까지 덮음, 방 구분은 벽)
    heights = sorted({r.ceiling for r in rooms.values()})
    if len(heights) != 1:
        raise ValueError(
            f"방 천장고가 달라 천장 하나로 만들 수 없음: {heights}"
            " (방별 천장고 지원은 별도 결정 필요)"
        )
    for s in level["slabs"]:
        xs = [p[0] for p in s["outline"]]
        ys = [p[1] for p in s["outline"]]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        name = names("Ceiling", s["id"])
        boxes = P.ceiling_boxes(x1 - x0, y1 - y0)
        _add_part(parts, P.PartMesh(name, "ceiling", boxes, "complex"))
        put(
            f"Ceiling_{s['id']}",
            s["id"],
            "ceiling",
            name,
            (x0, y0, heights[0]),
            0.0,
            "Structure/Ceiling",
        )

    for o in openings.values():
        wall = walls[o.wall]
        room_folder = folders[o.room]
        origin = (*wall.point(o.along0), o.sill if o.kind == "window" else 0.0)
        a = wall.angle
        if o.kind == "door":
            folder = f"{room_folder}/Doors/{o.ident}"
            if o.swing == "double-right":
                # IFC 처럼 열리는 쪽이 문 로컬 +Y: 벽 방향 + 180°, 끝점 원점(문틀은 대칭이라 메시 그대로)
                origin, a = (*wall.point(o.along1), 0.0), a + 180.0
            fname = names.door_frame(o)
            boxes = P.door_frame_boxes(o, wall.thickness)
            _add_part(parts, P.PartMesh(fname, "door_frame", boxes, "complex"))
            put(
                f"Door_{o.ident}_Frame", o.ident, "door_frame", fname, origin, a, folder
            )
            clear_w = o.width - 2 * P.DOOR_FRAME_FACE
            leaf_h = o.height - P.DOOR_FRAME_FACE
            for side, sign, hinge_x, glass in (
                ("Left", 1, P.DOOR_FRAME_FACE, True),
                ("Right", -1, o.width - P.DOOR_FRAME_FACE, False),
            ):
                lname = names.door_panel(clear_w / 2, leaf_h, side)
                boxes = P.leaf_boxes(clear_w / 2, leaf_h, sign, glass)
                _add_part(parts, P.PartMesh(lname, "door_panel", boxes, "box"))
                loc = _place(origin, a, (hinge_x, 0, 0))
                label = f"Door_{o.ident}_{side}"
                pose = Motion(yaw=door_open_yaw(o, side, config.opening_defaults))
                put(
                    label,
                    o.ident,
                    "door_panel",
                    lname,
                    loc,
                    a,
                    folder,
                    True,
                    None,
                    pose,
                )
        else:
            folder = f"{room_folder}/Windows/{o.ident}"
            slot = P.SLOT_FRAME_DARK if wall.exterior else P.SLOT_FRAME_WHITE
            fname = names.window_frame(o)
            boxes = P.window_frame_boxes(o, slot)
            _add_part(parts, P.PartMesh(fname, "window_frame", boxes, "complex"))
            put(
                f"Window_{o.ident}_Frame",
                o.ident,
                "window_frame",
                fname,
                origin,
                a,
                folder,
            )
            # 열 좌우는 실내에서 바깥을 본 좌우(IFC): 바깥이 벽 오른쪽 법선 쪽이면 열 0 이 Right
            col0_right = outward_sign(wall, rooms[o.room]) < 0
            for cell in P.window_cells(o):
                if cell.op == "fixed":
                    continue
                pos = P.window_panel_name(o, cell, col0_right)
                sname = names.window_panel(o, pos)
                boxes = P.sash_boxes(o, cell, slot)
                _add_part(parts, P.PartMesh(sname, "window_panel", boxes, "box"))
                loc = _place(origin, a, P.sash_pivot(o, cell))
                label = f"Window_{o.ident}_{pos}"
                pose = sash_open(o, cell, wall, rooms[o.room], config.opening_defaults)
                put(
                    label,
                    o.ident,
                    "window_panel",
                    sname,
                    loc,
                    a,
                    folder,
                    True,
                    None,
                    pose,
                )

    size = config.light_size
    lit = {rid: rc.grid for rid, rc in config.rooms.items() if rc.grid}
    if lit:
        led = names.led(size)
        _add_part(parts, P.PartMesh(led, "led", P.led_boxes(size), "none"))
    for rid, r in rooms.items():
        if rid not in lit:
            continue
        nx, ny = lit[rid]
        folder = f"{folders[rid]}/Lighting"
        n = 0
        for j in range(ny):
            for i in range(nx):
                n += 1
                cx = r.x0 + (r.x1 - r.x0) * (i + 0.5) / nx
                cy = r.y0 + (r.y1 - r.y0) * (j + 0.5) / ny
                put(
                    f"LED_{rid}_{n:02d}",
                    rid,
                    "led",
                    led,
                    (cx, cy, r.ceiling),
                    0.0,
                    folder,
                )
                light = {
                    "width_cm": (size[0] - 0.04) * 100,
                    "height_cm": (size[1] - 0.04) * 100,
                    "lumens": config.light_lumens,
                }
                z = r.ceiling - size[2] - 0.005
                put(
                    f"RectLight_{rid}_{n:02d}",
                    rid,
                    "rect_light",
                    None,
                    (cx, cy, z),
                    0.0,
                    folder,
                    light=light,
                )

    parts, placements = _split_glass(parts, placements)
    labels = [p.label for p in placements]
    if len(labels) != len(set(labels)):
        raise ValueError("배치 라벨 중복")
    placements = assign_bundles(placements)
    units = build_units(placements, openings, config)
    captures = (
        config.captures
        if config.captures is not None
        else auto_captures(rooms, walls, openings, columns)
    )
    model = SpaceModel(
        parts,
        placements,
        walls,
        openings,
        rooms,
        config,
        folders,
        captures,
        columns,
        units,
    )
    check_captures(model)  # 카메라 눈 둘레에 벽·기둥이 있으면 돌릴 때 너머가 보임
    return model


def _unit_owner(p: Placement, by_label: dict[str, Placement]) -> Placement | None:
    """문·창 부품이면 그 부품(유리는 붙은 본체), 아니면 None"""
    if p.kind in OPENING_KINDS:
        return p
    if (
        p.kind == "glass"
        and p.attach_to
        and by_label[p.attach_to].kind in OPENING_KINDS
    ):
        return by_label[p.attach_to]
    return None


def assign_bundles(placements: list[Placement]) -> list[Placement]:
    """묶음 정하기: 열리는 칸이 있는 개구부 전체는 unit, 조명·토글 그룹은 loose, 나머지 고정 메시는 packed"""
    by_label = {p.label: p for p in placements}
    moving = {p.ident for p in placements if p.movable and p.kind in OPENING_KINDS}
    out = []
    for p in placements:
        owner = _unit_owner(p, by_label)
        if owner is not None and owner.ident in moving:
            bundle = UNIT
        elif p.kind == "rect_light" or p.groups:
            bundle = LOOSE
        else:
            bundle = PACKED
        out.append(replace(p, bundle=bundle))
    return out


def _relative(
    origin: Placement, p: Placement
) -> tuple[tuple[float, float, float], float]:
    """틀 원점 기준 상대 위치(cm)·yaw(도)"""
    a = math.radians(-origin.yaw)
    dx, dy = p.location[0] - origin.location[0], p.location[1] - origin.location[1]
    loc = (
        round(dx * math.cos(a) - dy * math.sin(a), 4) + 0.0,
        round(dx * math.sin(a) + dy * math.cos(a), 4) + 0.0,
        round(p.location[2] - origin.location[2], 4) + 0.0,
    )
    return loc, round(p.yaw - origin.yaw, 4) + 0.0


def blueprint_name(
    asset: str, opening: Opening, unit_parts, parent: str, component: str
) -> str:
    """BP 이름: BP_<Asset>_<Door|Window>_<W>x<H>_<해시 6자>.

    해시는 BP 내용을 정하는 모든 것(부품 메시·상대 변환·동작·부모 부품·mobility, 부모 클래스, 구현 컴포넌트)
    """
    content = {
        "parts": [
            [u.name, u.mesh, u.location, u.yaw, u.parent, u.movable, u.motion]
            for u in unit_parts
        ],
        "parent": parent,
        "component": component,
    }
    text = json.dumps(content, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:BP_HASH_LEN]
    kind = "Door" if opening.kind == "door" else "Window"
    w, h = round(opening.width * 100), round(opening.height * 100)
    return f"BP_{asset}_{kind}_{w}x{h}_{digest}"


def build_units(
    placements: list[Placement], openings: dict[str, Opening], config: SceneConfig
) -> dict[str, Unit]:
    """unit 묶음 배치 → 개구부별 문·창 BP 단위(부품 상대 변환과 계약 동작)"""
    by_label = {p.label: p for p in placements}
    out = {}
    for oid in sorted({p.ident for p in placements if p.bundle == UNIT}):
        o = openings[oid]
        members = [p for p in placements if p.bundle == UNIT and p.ident == oid]
        frame = next(p for p in members if p.kind in ("door_frame", "window_frame"))
        prefix = ("Door_" if o.kind == "door" else "Window_") + oid + "_"
        parts = []
        for p in members:
            if not p.label.startswith(prefix):
                raise ValueError(
                    f"개구부 {oid} 부품 라벨 {p.label} 이 {prefix} 로 시작하지 않음"
                )
            name = p.label[len(prefix) :]
            if p.attach_to:
                body = by_label[p.attach_to]
                loc, yaw, parent = (0.0, 0.0, 0.0), 0.0, body.label[len(prefix) :]
                movable, role = body.movable, "Glass"
            else:
                (loc, yaw), parent = _relative(frame, p), ""
                movable, role = p.movable, ROLES[p.kind]
            motion = to_contract(p.open, p.yaw) if p.open else {"Type": "None"}
            parts.append(
                UnitPart(name, p.label, p.mesh, loc, yaw, parent, movable, role, motion)
            )
        # 부모 부품이 먼저 오게(유리는 본체 뒤)
        parts.sort(key=lambda u: (u.parent != "", u.label))
        classes = config.level_builder
        default_parent = (
            classes.door_parent if o.kind == "door" else classes.window_parent
        )
        parent_class = o.parent or default_parent
        component = o.component or classes.opening_component
        bp = blueprint_name(config.asset_name, o, parts, parent_class, component)
        out[oid] = Unit(
            oid,
            o.kind,
            bp,
            frame.location,
            frame.yaw,
            frame.folder,
            tuple(parts),
            parent_class,
            component,
        )
    return out
