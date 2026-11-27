"""공간 폴더(floorplan.yaml) → 부품·배치 목록(Model)"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import parts as P
from .coords import EPS, rotate, to_ue, ue_yaw
from .floorplan import (
    Opening,
    Room,
    Wall,
    build_openings,
    build_walls,
    load_floorplan,
    read_rooms,
)

# --- 공간별 값(2단계에서 scene.yaml 로 이동) -------------------------------------------
ROOM_FOLDERS = {"R01": "R01_MonitoringRoom", "R02": "R02_TestLab"}
ROOM_BOUNDARY_WALLS = {"R01": ("W2", "W3", "W4"), "R02": ("W1", "W2", "W4", "W5")}
LED_GRID = {"R01": (3, 1), "R02": (3, 2)}
LED_SIZE = (1.2, 0.3, 0.05)
ASSET_PREFIX = "DT"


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


@dataclass(frozen=True)
class Model:
    """도면에서 만든 부품·배치·벽·개구부·방"""

    parts: dict[str, P.Part]
    placements: list[Placement]
    walls: dict[str, Wall]
    openings: dict[str, Opening]
    rooms: dict[str, Room]


def _add_part(parts: dict[str, P.Part], part: P.Part) -> None:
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


def build_model(space_dir: Path) -> Model:
    """공간 폴더 → 부품·배치·벽·개구부"""
    doc = load_floorplan(Path(space_dir) / "floorplan.yaml")
    level = doc["levels"][0]
    default_t = float(doc.get("defaults", {}).get("wall_thickness", 0.1))
    exterior = {
        w["id"]
        for w in level["walls"]
        if float(w.get("thickness", default_t)) > default_t + EPS
    }
    rooms = read_rooms(level)
    walls = build_walls(level, default_t, exterior)
    openings = build_openings(level, walls, rooms, ROOM_BOUNDARY_WALLS, {})
    names = P.Names(ASSET_PREFIX)
    parts: dict[str, P.Part] = {}
    placements: list[Placement] = []

    def put(label, ident, kind, mesh, src, angle, folder, movable=False, light=None):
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
            )
        )

    for s in level["slabs"]:
        xs = [p[0] for p in s["outline"]]
        ys = [p[1] for p in s["outline"]]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        name = names("Floor", s["id"])
        _add_part(
            parts, P.Part(name, "floor", P.floor_boxes(x1 - x0, y1 - y0), "complex")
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
        _add_part(parts, P.Part(name, "wall", P.wall_boxes(wall, ops), "complex"))
        put(
            f"Wall_{wall.ident}",
            wall.ident,
            "wall",
            name,
            (*wall.start, 0.0),
            wall.angle,
            "Structure/Walls",
        )

    for c in level["columns"]:
        sx, sy = (float(v) for v in c["size"])
        name = names("Column", c["id"])
        _add_part(
            parts,
            P.Part(
                name,
                "column",
                P.column_boxes(sx, sy, float(level["height"])),
                "complex",
            ),
        )
        at = (c["at"][0] + sx / 2, c["at"][1] + sy / 2, 0.0)
        put(f"Column_{c['id']}", c["id"], "column", name, at, 0.0, "Structure/Columns")

    for rid, r in rooms.items():
        name = names("Ceiling", rid)
        _add_part(
            parts,
            P.Part(
                name, "ceiling", P.ceiling_boxes(r.x1 - r.x0, r.y1 - r.y0), "complex"
            ),
        )
        put(
            f"Ceiling_{rid}",
            rid,
            "ceiling",
            name,
            (r.x0, r.y0, r.ceiling),
            0.0,
            "Structure/Ceiling",
        )

    for o in openings.values():
        wall = walls[o.wall]
        room_folder = ROOM_FOLDERS[o.room]
        origin = (*wall.point(o.along0), o.sill if o.kind == "window" else 0.0)
        a = wall.angle
        if o.kind == "door":
            folder = f"{room_folder}/Doors/{o.ident}"
            fname = names.door_frame(o)
            _add_part(
                parts,
                P.Part(
                    fname,
                    "door_frame",
                    P.door_frame_boxes(o, wall.thickness),
                    "complex",
                ),
            )
            put(
                f"Door_{o.ident}_Frame", o.ident, "door_frame", fname, origin, a, folder
            )
            clear_w = o.width - 2 * P.DOOR_FRAME_FACE
            leaf_h = o.height - P.DOOR_FRAME_FACE
            for side, sign, hinge_x, glass in (
                ("L", 1, P.DOOR_FRAME_FACE, True),
                ("R", -1, o.width - P.DOOR_FRAME_FACE, False),
            ):
                lname = names.door_leaf(o, side)
                _add_part(
                    parts,
                    P.Part(
                        lname,
                        "door_leaf",
                        P.leaf_boxes(clear_w / 2, leaf_h, sign, glass),
                        "box",
                    ),
                )
                loc = _place(origin, a, (hinge_x, 0, 0))
                put(
                    f"Door_{o.ident}_Leaf{side}",
                    o.ident,
                    "door_leaf",
                    lname,
                    loc,
                    a,
                    folder,
                    movable=True,
                )
        else:
            folder = f"{room_folder}/Windows/{o.ident}"
            slot = P.SLOT_FRAME_DARK if wall.exterior else P.SLOT_FRAME_WHITE
            fname = names.window_frame(o)
            _add_part(
                parts,
                P.Part(fname, "window_frame", P.window_frame_boxes(o, slot), "complex"),
            )
            put(
                f"Window_{o.ident}_Frame",
                o.ident,
                "window_frame",
                fname,
                origin,
                a,
                folder,
            )
            for cell in P.window_cells(o):
                if cell.op == "fixed":
                    continue
                sname = names.window_sash(o, cell)
                _add_part(
                    parts,
                    P.Part(sname, "window_sash", P.sash_boxes(o, cell, slot), "box"),
                )
                loc = _place(origin, a, P.sash_pivot(o, cell))
                label = f"Window_{o.ident}_Sash_{cell.row}{cell.col}"
                put(label, o.ident, "window_sash", sname, loc, a, folder, movable=True)

    led = names.led(LED_SIZE)
    _add_part(parts, P.Part(led, "led", P.led_boxes(LED_SIZE), "none"))
    for rid, r in rooms.items():
        nx, ny = LED_GRID[rid]
        folder = f"{ROOM_FOLDERS[rid]}/Lighting"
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
                    "width_cm": (LED_SIZE[0] - 0.04) * 100,
                    "height_cm": (LED_SIZE[1] - 0.04) * 100,
                }
                z = r.ceiling - LED_SIZE[2] - 0.005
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

    labels = [p.label for p in placements]
    if len(labels) != len(set(labels)):
        raise ValueError("배치 라벨 중복")
    return Model(parts, placements, walls, openings, rooms)
