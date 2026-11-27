"""dt-space 도면 YAML → 부품(메시) 목록과 배치 목록. 블렌더·언리얼 스크립트 공용 순수 모듈.

- 의존: PyYAML(`yaml.safe_load` 만, C 확장 불필요 — 블렌더 3.13·언리얼 3.11 이 같은 .pylib 공유)
- 원본 좌표: m, 오른손, x 동·y 북·z 위. 메시 로컬 좌표도 같은 손잡이(m)로 내보냄
- 언리얼 변환: 위치 (x, -y, z)×100 cm, yaw = -θ(원본 반시계 각). FBX 가 메시 로컬 y 를 같은 방식으로 뒤집는 것을 전제
  (check_dtspace_level.py 의 y 방향 독립 검사로 확인)
- YAML 해석 규칙
  - 개구부 offset: 벽 from 에서 개구부 중심까지 거리(anchor 무시)
  - panels.rows: 아래→위 칸 높이, cols: 벽 from→to 칸 폭, operation: 아래 행부터
  - 벽 끝: 다른 벽 끝과 만나면(L) 상대 벽 두께 절반만큼 늘림, 다른 벽 몸체에 닿으면(T) 그대로
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# --- 사용자 결정·가정값(원본 YAML 에 없는 것) -------------------------------------------
ROOM_FOLDERS = {"R01": "R01_MonitoringRoom", "R02": "R02_TestLab"}
# 방 경계 벽(사용자): 모니터링룸 동·서·북, 실증실험실 동·서·남·북
ROOM_BOUNDARY_WALLS = {"R01": ("W2", "W3", "W4"), "R02": ("W1", "W2", "W4", "W5")}
LED_GRID = {"R01": (3, 1), "R02": (3, 2)}  # (x 방향 개수, y 방향 개수), 가정
LED_SIZE = (1.2, 0.3, 0.05)  # 평판등 가로(x)·세로(y)·두께, 사진 추정 가정
SLAB_THICKNESS = 0.2  # 가정
DOOR_FRAME_FACE = 0.05  # 문틀 정면 폭, 가정
DOOR_FRAME_PROTRUDE = 0.01  # 벽면 밖으로 나온 문틀 두께(한쪽), 가정
DOOR_LEAF_THICKNESS = 0.04  # 가정
WIN_FRAME = 0.05  # 창틀 단면 50×50 mm, 가정
SASH_FACE = 0.04  # 창짝 틀 정면 폭, 가정
SASH_DEPTH = 0.04
SLIDING_DEPTH = 0.025  # 미닫이 레일 깊이(두 창짝이 ±12.5 mm 엇갈림)
GLASS = 0.006
# D1 사진 기준 문짝 세부(문짝 로컬, 경첩에서 잰 거리): 세로 비전 유리·레버 손잡이
LEAF_GLASS_X = (0.42, 0.60)
LEAF_GLASS_Z = (0.25, 1.85)
HANDLE_FROM_EDGE = 0.07  # 문짝 맞닿는 가장자리에서 손잡이 축까지
HANDLE_Z = 1.0

SLOT_WALL = "Paint_Wall"
SLOT_FLOOR = "Floor"
SLOT_CEILING = "Ceiling"
SLOT_DOOR = "Paint_Door"
SLOT_FRAME_DARK = "Frame_Dark"
SLOT_FRAME_WHITE = "Frame_White"
SLOT_GLASS = "Glass"
SLOT_METAL = "Metal"
SLOT_LED_HOUSING = "LED_Housing"
SLOT_EMISSIVE = "Emissive"

EPS = 1e-6


@dataclass(frozen=True)
class Box:
    """메시 로컬 축 정렬 상자(m). plane_down=True 면 z0 높이의 아래 향한 사각 면 하나"""

    x0: float
    y0: float
    z0: float
    x1: float
    y1: float
    z1: float
    slot: str
    plane_down: bool = False

    def __post_init__(self) -> None:
        thin = self.z1 - self.z0
        if self.x1 - self.x0 <= EPS or self.y1 - self.y0 <= EPS or (thin <= EPS and not self.plane_down):
            raise ValueError(f"상자 크기 오류: {self}")


@dataclass(frozen=True)
class Part:
    """모델링할 메시 하나(원점=피벗)"""

    name: str
    kind: str
    boxes: tuple[Box, ...]
    collision: str  # complex | box | none

    def bounds(self) -> tuple[float, float, float, float, float, float]:
        return (
            min(b.x0 for b in self.boxes),
            min(b.y0 for b in self.boxes),
            min(b.z0 for b in self.boxes),
            max(b.x1 for b in self.boxes),
            max(b.y1 for b in self.boxes),
            max(b.z1 for b in self.boxes),
        )

    def slots(self) -> list[str]:
        return sorted({b.slot for b in self.boxes})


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
class Wall:
    ident: str
    start: tuple[float, float]  # 늘린 시작점
    direction: tuple[float, float]  # 단위 벡터
    length: float  # 늘린 길이
    thickness: float
    ext_start: float  # 시작 쪽으로 늘린 길이
    height: float
    exterior: bool

    @property
    def angle(self) -> float:
        return math.degrees(math.atan2(self.direction[1], self.direction[0]))

    def point(self, along: float, side: float = 0.0) -> tuple[float, float]:
        """늘린 시작점 기준 벽 방향 along, 왼쪽 법선 side 만큼 간 원본 좌표"""
        dx, dy = self.direction
        return (self.start[0] + dx * along - dy * side, self.start[1] + dy * along + dx * side)


@dataclass(frozen=True)
class Opening:
    ident: str
    kind: str  # door | window
    wall: str
    along0: float  # 늘린 벽 시작점 기준 개구부 시작
    width: float
    sill: float
    height: float
    rows: tuple[float, ...]
    cols: tuple[float, ...]
    operation: tuple[tuple[str, ...], ...]
    room: str

    @property
    def along1(self) -> float:
        return self.along0 + self.width


@dataclass(frozen=True)
class Model:
    parts: dict[str, Part]
    placements: list[Placement]
    walls: dict[str, Wall]
    openings: dict[str, Opening]
    rooms: dict[str, tuple[float, float, float, float, float]]  # x0, y0, x1, y1, 천장고


# --- 좌표 변환 -----------------------------------------------------------------------
def to_ue(x: float, y: float, z: float) -> tuple[float, float, float]:
    """원본 m → 언리얼 cm(y 반전)"""
    return (round(x * 100.0, 4), round(-y * 100.0, 4), round(z * 100.0, 4))


def ue_yaw(angle_deg: float) -> float:
    """원본 반시계 각 → 언리얼 yaw((-180, 180])"""
    yaw = -angle_deg
    while yaw <= -180.0:
        yaw += 360.0
    while yaw > 180.0:
        yaw -= 360.0
    return round(yaw + 0.0, 6)


def rotate(vec: tuple[float, float], angle_deg: float) -> tuple[float, float]:
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    return (vec[0] * c - vec[1] * s, vec[0] * s + vec[1] * c)


# --- YAML 읽기 -----------------------------------------------------------------------
def load_yaml(path: Path) -> dict:
    """도면 YAML 읽기(safe_load 전용)"""
    with open(path, encoding="utf-8") as f:
        doc = yaml.safe_load(f)
    if not isinstance(doc, dict) or doc.get("schema_version") != 1:
        raise ValueError(f"도면 읽기 실패: schema_version 1 아님 ({path})")
    if len(doc.get("levels", [])) != 1:
        raise ValueError(f"도면 읽기 실패: 층 1개만 지원 ({path})")
    return doc


def _close(a, b) -> bool:
    return abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6


def _on_segment(p, a, b) -> bool:
    ax, ay = a
    bx, by = b
    length = math.hypot(bx - ax, by - ay)
    cross = ((bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax)) / length
    t = ((p[0] - ax) * (bx - ax) + (p[1] - ay) * (by - ay)) / (length * length)
    return abs(cross) < 1e-6 and EPS < t < 1 - EPS


def build_walls(level: dict, default_t: float) -> dict[str, Wall]:
    raw = level["walls"]
    out = {}
    for w in raw:
        a, b = tuple(w["from"]), tuple(w["to"])
        t = float(w.get("thickness", default_t))
        exts = []
        for end in (a, b):
            ext = 0.0
            for o in raw:
                if o is w:
                    continue
                oa, ob = tuple(o["from"]), tuple(o["to"])
                if _close(end, oa) or _close(end, ob):
                    ext = max(ext, float(o.get("thickness", default_t)) / 2)
                elif _on_segment(end, oa, ob):
                    pass  # T자: 늘리지 않음
            exts.append(ext)
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        start = (a[0] - d[0] * exts[0], a[1] - d[1] * exts[0])
        out[w["id"]] = Wall(
            ident=w["id"],
            start=start,
            direction=d,
            length=length + exts[0] + exts[1],
            thickness=t,
            ext_start=exts[0],
            height=float(level["height"]),
            exterior=t > default_t + EPS,
        )
    return out


def _room_of(op_id: str, wall: Wall, center_along: float, rooms: dict) -> str:
    """경계 벽 목록에 그 벽이 있고, 개구부 중심이 벽 방향으로 방 범위 안인 방"""
    cx, cy = wall.point(center_along)
    along_x = abs(wall.direction[0]) > 0.5
    hits = []
    for rid, walls in ROOM_BOUNDARY_WALLS.items():
        x0, y0, x1, y1, _ = rooms[rid]
        inside = (x0 - EPS <= cx <= x1 + EPS) if along_x else (y0 - EPS <= cy <= y1 + EPS)
        if wall.ident in walls and inside:
            hits.append(rid)
    if len(hits) != 1:
        raise ValueError(f"개구부 {op_id} 방 배정 실패: 후보 {hits}")
    return hits[0]


def build_openings(level: dict, walls: dict[str, Wall], rooms: dict) -> dict[str, Opening]:
    out = {}
    for o in level["openings"]:
        wall = walls[o["wall"]]
        width, height = float(o["width"]), float(o["height"])
        center = wall.ext_start + float(o["offset"])
        along0 = center - width / 2
        if along0 < -EPS or along0 + width > wall.length + EPS:
            raise ValueError(f"개구부 {o['id']} 벽 {wall.ident} 범위 밖")
        panels = o.get("panels") or {}
        rows = tuple(float(v) for v in panels.get("rows", [height]))
        cols = tuple(float(v) for v in panels.get("cols", [width]))
        op = tuple(tuple(r) for r in panels.get("operation", [["fixed"] * len(cols)] * len(rows)))
        if o["type"] == "window":
            if abs(sum(rows) - height) > 1e-6 or abs(sum(cols) - width) > 1e-6:
                raise ValueError(f"창 {o['id']} 칸 합계가 크기와 다름")
            if len(op) != len(rows) or any(len(r) != len(cols) for r in op):
                raise ValueError(f"창 {o['id']} operation 모양이 rows×cols 와 다름")
        out[o["id"]] = Opening(
            ident=o["id"],
            kind=o["type"],
            wall=wall.ident,
            along0=along0,
            width=width,
            sill=float(o.get("sill", 0.0)),
            height=height,
            rows=rows,
            cols=cols,
            operation=op,
            room=_room_of(o["id"], wall, center, rooms),
        )
    return out


# --- 부품 상자 ------------------------------------------------------------------------
def _wall_boxes(wall: Wall, openings: list[Opening]) -> tuple[Box, ...]:
    """개구부 좌우·위·아래를 상자로 나눈 벽(로컬 x=벽 방향, y=두께 중심, z=바닥)"""
    t2 = wall.thickness / 2
    cuts = sorted({0.0, wall.length, *[o.along0 for o in openings], *[o.along1 for o in openings]})
    boxes = []
    for x0, x1 in itertools.pairwise(cuts):
        if x1 - x0 <= EPS:
            continue
        mid = (x0 + x1) / 2
        hole = [o for o in openings if o.along0 - EPS <= mid <= o.along1 + EPS]
        if len(hole) > 1:
            raise ValueError(f"벽 {wall.ident} 개구부 겹침: {[o.ident for o in hole]}")
        if not hole:
            boxes.append(Box(x0, -t2, 0.0, x1, t2, wall.height, SLOT_WALL))
            continue
        o = hole[0]
        if o.sill > EPS:
            boxes.append(Box(x0, -t2, 0.0, x1, t2, o.sill, SLOT_WALL))
        top = o.sill + o.height
        if top < wall.height - EPS:
            boxes.append(Box(x0, -t2, top, x1, t2, wall.height, SLOT_WALL))
    return tuple(boxes)


def door_frame_name(o: Opening) -> str:
    return f"SM_DT_DoorFrame_{round(o.width * 1000)}x{round(o.height * 1000)}"


def door_leaf_name(o: Opening, side: str) -> str:
    return f"SM_DT_DoorLeaf_{side}"


def _door_frame_boxes(o: Opening, wall_t: float) -> tuple[Box, ...]:
    f = DOOR_FRAME_FACE
    d = wall_t / 2 + DOOR_FRAME_PROTRUDE
    return (
        Box(0.0, -d, 0.0, f, d, o.height, SLOT_DOOR),
        Box(o.width - f, -d, 0.0, o.width, d, o.height, SLOT_DOOR),
        Box(f, -d, o.height - f, o.width - f, d, o.height, SLOT_DOOR),
    )


def _leaf_boxes(leaf_w: float, leaf_h: float, sign: int, glass: bool) -> tuple[Box, ...]:
    """문짝(경첩 축 원점, sign=+1 이면 +x 로, -1 이면 -x 로 펼침)"""
    t2 = DOOR_LEAF_THICKNESS / 2

    def bx(a: float, b: float, z0: float, z1: float, y0=-t2, y1=t2, slot=SLOT_DOOR) -> Box:
        lo, hi = sorted((sign * a, sign * b))
        return Box(lo, y0, z0, hi, y1, z1, slot)

    boxes = []
    if glass:
        gx0, gx1 = LEAF_GLASS_X
        gz0, gz1 = LEAF_GLASS_Z
        boxes += [
            bx(0.0, gx0, 0.0, leaf_h),
            bx(gx1, leaf_w, 0.0, leaf_h),
            bx(gx0, gx1, 0.0, gz0),
            bx(gx0, gx1, gz1, leaf_h),
            bx(gx0, gx1, gz0, gz1, -GLASS / 2, GLASS / 2, SLOT_GLASS),
        ]
    else:
        boxes.append(bx(0.0, leaf_w, 0.0, leaf_h))
    hx = leaf_w - HANDLE_FROM_EDGE
    for face in (1, -1):  # 양면 레버: 장식판 + 경첩 쪽으로 뻗은 손잡이
        y_in, y_mid, y_out = t2, t2 + 0.012, t2 + 0.055
        ys = sorted((face * y_in, face * y_out))
        boxes.append(
            bx(
                hx - 0.025,
                hx + 0.025,
                HANDLE_Z - 0.04,
                HANDLE_Z + 0.04,
                *sorted((face * y_in, face * y_mid)),
                slot=SLOT_METAL,
            )
        )
        boxes.append(bx(hx - 0.01, hx + 0.01, HANDLE_Z - 0.01, HANDLE_Z + 0.01, *ys, slot=SLOT_METAL))
        boxes.append(
            bx(
                hx - 0.13,
                hx + 0.01,
                HANDLE_Z - 0.01,
                HANDLE_Z + 0.01,
                *sorted((face * (y_out - 0.02), face * y_out)),
                slot=SLOT_METAL,
            )
        )
    return tuple(boxes)


@dataclass(frozen=True)
class Cell:
    row: int
    col: int
    op: str
    x0: float  # 틀 로컬 맑은 칸(틀·중간틀 안쪽)
    x1: float
    z0: float
    z1: float


def window_cells(o: Opening) -> list[Cell]:
    """칸별 맑은 범위. 미닫이끼리 맞닿은 곳은 중간틀 없음"""
    xs = [0.0]
    for c in o.cols:
        xs.append(xs[-1] + c)
    zs = [0.0]
    for r in o.rows:
        zs.append(zs[-1] + r)
    cells = []
    for r in range(len(o.rows)):
        for c in range(len(o.cols)):
            op = o.operation[r][c]
            left_sliding_pair = c > 0 and op == "sliding" and o.operation[r][c - 1] == "sliding"
            right_sliding_pair = c + 1 < len(o.cols) and op == "sliding" and o.operation[r][c + 1] == "sliding"
            x0 = xs[c] + (WIN_FRAME if c == 0 else (0.0 if left_sliding_pair else WIN_FRAME / 2))
            x1 = xs[c + 1] - (WIN_FRAME if c + 1 == len(o.cols) else (0.0 if right_sliding_pair else WIN_FRAME / 2))
            z0 = zs[r] + (WIN_FRAME if r == 0 else WIN_FRAME / 2)
            z1 = zs[r + 1] - (WIN_FRAME if r + 1 == len(o.rows) else WIN_FRAME / 2)
            cells.append(Cell(r, c, op, x0, x1, z0, z1))
    return cells


def window_frame_name(o: Opening) -> str:
    return f"SM_DT_Window_{o.ident}_Frame"


def window_sash_name(o: Opening, cell: Cell) -> str:
    return f"SM_DT_Window_{o.ident}_Sash_{cell.row}{cell.col}"


def _window_frame_boxes(o: Opening, slot: str) -> tuple[Box, ...]:
    f, d = WIN_FRAME, WIN_FRAME / 2
    w, h = o.width, o.height
    boxes = [
        Box(0.0, -d, 0.0, w, d, f, slot),
        Box(0.0, -d, h - f, w, d, h, slot),
        Box(0.0, -d, f, f, d, h - f, slot),
        Box(w - f, -d, f, w, d, h - f, slot),
    ]
    zs = [0.0]
    for r in o.rows:
        zs.append(zs[-1] + r)
    for z in zs[1:-1]:  # 가로 중간틀
        boxes.append(Box(f, -d, z - f / 2, w - f, d, z + f / 2, slot))
    xs = [0.0]
    for c in o.cols:
        xs.append(xs[-1] + c)
    for r in range(len(o.rows)):
        rz0 = zs[r] + (f if r == 0 else f / 2)
        rz1 = zs[r + 1] - (f if r + 1 == len(o.rows) else f / 2)
        for c in range(1, len(o.cols)):
            if o.operation[r][c - 1] == "sliding" and o.operation[r][c] == "sliding":
                continue
            boxes.append(Box(xs[c] - f / 2, -d, rz0, xs[c] + f / 2, d, rz1, slot))
    for cell in window_cells(o):
        if cell.op == "fixed":
            boxes.append(Box(cell.x0, -GLASS / 2, cell.z0, cell.x1, GLASS / 2, cell.z1, SLOT_GLASS))
    return tuple(boxes)


def sash_pivot(o: Opening, cell: Cell) -> tuple[float, float, float]:
    """틀 로컬 창짝 피벗(경첩·레일 위치)"""
    if cell.op == "top-hung":
        return (cell.x0, 0.0, cell.z1)
    if cell.op == "side-hung-start":
        return (cell.x0, 0.0, cell.z0)
    if cell.op == "side-hung-end":
        return (cell.x1, 0.0, cell.z0)
    if cell.op == "sliding":
        stagger = SLIDING_DEPTH / 2 if cell.col % 2 == 0 else -SLIDING_DEPTH / 2
        return (cell.x0, stagger, cell.z0)
    raise ValueError(f"창 {o.ident} 지원하지 않는 개폐 방식: {cell.op}")


def _sash_boxes(o: Opening, cell: Cell, slot: str) -> tuple[Box, ...]:
    """피벗 원점 창짝: 둘레 틀 + 유리"""
    w, h = cell.x1 - cell.x0, cell.z1 - cell.z0
    x0, z0 = 0.0, 0.0
    if cell.op == "sliding":
        # 맞닿는 미닫이 쪽으로 겹침(가운데 맞닿는 곳만)
        ops = o.operation[cell.row]
        if cell.col + 1 < len(ops) and ops[cell.col + 1] == "sliding":
            w += WIN_FRAME / 2
        if cell.col > 0 and ops[cell.col - 1] == "sliding":
            x0 -= WIN_FRAME / 2
            w += WIN_FRAME / 2
        depth = SLIDING_DEPTH
    else:
        depth = SASH_DEPTH
    if cell.op == "top-hung":
        z0 = -h
    elif cell.op == "side-hung-end":
        x0 = -w
    d = depth / 2
    s = SASH_FACE
    x1, z1 = x0 + w, z0 + h
    return (
        Box(x0, -d, z0, x1, d, z0 + s, slot),
        Box(x0, -d, z1 - s, x1, d, z1, slot),
        Box(x0, -d, z0 + s, x0 + s, d, z1 - s, slot),
        Box(x1 - s, -d, z0 + s, x1, d, z1 - s, slot),
        Box(x0 + s, -GLASS / 2, z0 + s, x1 - s, GLASS / 2, z1 - s, SLOT_GLASS),
    )


def _led_boxes() -> tuple[Box, ...]:
    lx, ly, lz = LED_SIZE
    return (
        Box(-lx / 2, -ly / 2, -lz, lx / 2, ly / 2, 0.0, SLOT_LED_HOUSING),
        Box(-lx / 2 + 0.02, -ly / 2 + 0.02, -lz - 0.002, lx / 2 - 0.02, ly / 2 - 0.02, -lz, SLOT_EMISSIVE),
    )


# --- 모델 조립 -----------------------------------------------------------------------
def _add_part(parts: dict[str, Part], part: Part) -> None:
    old = parts.get(part.name)
    if old is not None and old != part:
        raise ValueError(f"메시 {part.name} 이름 충돌: 같은 이름에 다른 모양")
    parts[part.name] = part


def _place(frame_origin, angle: float, local: tuple[float, float, float]) -> tuple[float, float, float]:
    """틀 원점(원본 xy, z) + 벽 각도로 돌린 로컬 → 원본 좌표"""
    rx, ry = rotate((local[0], local[1]), angle)
    return (frame_origin[0] + rx, frame_origin[1] + ry, frame_origin[2] + local[2])


def build_model(path: Path) -> Model:
    """도면 YAML → 부품·배치·벽·개구부"""
    doc = load_yaml(path)
    level = doc["levels"][0]
    default_t = float(doc.get("defaults", {}).get("wall_thickness", 0.1))
    rooms = {}
    for s in level["spaces"]:
        xs = [p[0] for p in s["outline"]]
        ys = [p[1] for p in s["outline"]]
        if len(s["outline"]) != 4:
            raise ValueError(f"방 {s['id']} 외곽이 사각형 아님")
        rooms[s["id"]] = (min(xs), min(ys), max(xs), max(ys), float(s.get("ceiling_height", level["height"])))
    walls = build_walls(level, default_t)
    openings = build_openings(level, walls, rooms)
    parts: dict[str, Part] = {}
    placements: list[Placement] = []

    def put(label, ident, kind, mesh, src, angle, folder, movable=False, light=None):
        placements.append(Placement(label, ident, kind, mesh, to_ue(*src), ue_yaw(angle), folder, movable, light or {}))

    for s in level["slabs"]:
        xs = [p[0] for p in s["outline"]]
        ys = [p[1] for p in s["outline"]]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        name = f"SM_DT_Floor_{s['id']}"
        _add_part(parts, Part(name, "floor", (Box(0, 0, -SLAB_THICKNESS, x1 - x0, y1 - y0, 0, SLOT_FLOOR),), "complex"))
        put(f"Floor_{s['id']}", s["id"], "floor", name, (x0, y0, 0.0), 0.0, "Structure/Floor")

    for wall in walls.values():
        name = f"SM_DT_Wall_{wall.ident}"
        ops = [o for o in openings.values() if o.wall == wall.ident]
        _add_part(parts, Part(name, "wall", _wall_boxes(wall, ops), "complex"))
        put(f"Wall_{wall.ident}", wall.ident, "wall", name, (*wall.start, 0.0), wall.angle, "Structure/Walls")

    for c in level["columns"]:
        sx, sy = (float(v) for v in c["size"])
        name = f"SM_DT_Column_{c['id']}"
        h = float(level["height"])
        _add_part(parts, Part(name, "column", (Box(-sx / 2, -sy / 2, 0, sx / 2, sy / 2, h, SLOT_WALL),), "complex"))
        put(
            f"Column_{c['id']}",
            c["id"],
            "column",
            name,
            (c["at"][0] + sx / 2, c["at"][1] + sy / 2, 0.0),
            0.0,
            "Structure/Columns",
        )

    for rid, (x0, y0, x1, y1, ch) in rooms.items():
        name = f"SM_DT_Ceiling_{rid}"
        _add_part(
            parts, Part(name, "ceiling", (Box(0, 0, 0, x1 - x0, y1 - y0, 0, SLOT_CEILING, plane_down=True),), "complex")
        )
        put(f"Ceiling_{rid}", rid, "ceiling", name, (x0, y0, ch), 0.0, "Structure/Ceiling")

    for o in openings.values():
        wall = walls[o.wall]
        room_folder = ROOM_FOLDERS[o.room]
        origin = (*wall.point(o.along0), o.sill if o.kind == "window" else 0.0)
        a = wall.angle
        if o.kind == "door":
            folder = f"{room_folder}/Doors/{o.ident}"
            fname = door_frame_name(o)
            _add_part(parts, Part(fname, "door_frame", _door_frame_boxes(o, wall.thickness), "complex"))
            put(f"Door_{o.ident}_Frame", o.ident, "door_frame", fname, origin, a, folder)
            clear_w = o.width - 2 * DOOR_FRAME_FACE
            leaf_h = o.height - DOOR_FRAME_FACE
            for side, sign, hinge_x, glass in (
                ("L", 1, DOOR_FRAME_FACE, True),
                ("R", -1, o.width - DOOR_FRAME_FACE, False),
            ):
                lname = door_leaf_name(o, side)
                _add_part(parts, Part(lname, "door_leaf", _leaf_boxes(clear_w / 2, leaf_h, sign, glass), "box"))
                put(
                    f"Door_{o.ident}_Leaf{side}",
                    o.ident,
                    "door_leaf",
                    lname,
                    _place(origin, a, (hinge_x, 0, 0)),
                    a,
                    folder,
                    movable=True,
                )
        else:
            folder = f"{room_folder}/Windows/{o.ident}"
            slot = SLOT_FRAME_DARK if wall.exterior else SLOT_FRAME_WHITE
            fname = window_frame_name(o)
            _add_part(parts, Part(fname, "window_frame", _window_frame_boxes(o, slot), "complex"))
            put(f"Window_{o.ident}_Frame", o.ident, "window_frame", fname, origin, a, folder)
            for cell in window_cells(o):
                if cell.op == "fixed":
                    continue
                sname = window_sash_name(o, cell)
                _add_part(parts, Part(sname, "window_sash", _sash_boxes(o, cell, slot), "box"))
                put(
                    f"Window_{o.ident}_Sash_{cell.row}{cell.col}",
                    o.ident,
                    "window_sash",
                    sname,
                    _place(origin, a, sash_pivot(o, cell)),
                    a,
                    folder,
                    movable=True,
                )

    led = "SM_DT_LEDPanel_1200x300"
    _add_part(parts, Part(led, "led", _led_boxes(), "none"))
    for rid, (x0, y0, x1, y1, ch) in rooms.items():
        nx, ny = LED_GRID[rid]
        folder = f"{ROOM_FOLDERS[rid]}/Lighting"
        n = 0
        for j in range(ny):
            for i in range(nx):
                n += 1
                cx = x0 + (x1 - x0) * (i + 0.5) / nx
                cy = y0 + (y1 - y0) * (j + 0.5) / ny
                put(f"LED_{rid}_{n:02d}", rid, "led", led, (cx, cy, ch), 0.0, folder)
                put(
                    f"RectLight_{rid}_{n:02d}",
                    rid,
                    "rect_light",
                    None,
                    (cx, cy, ch - LED_SIZE[2] - 0.005),
                    0.0,
                    folder,
                    light={"width_cm": (LED_SIZE[0] - 0.04) * 100, "height_cm": (LED_SIZE[1] - 0.04) * 100},
                )

    labels = [p.label for p in placements]
    if len(labels) != len(set(labels)):
        raise ValueError("배치 라벨 중복")
    return Model(parts, placements, walls, openings, rooms)


def ue_mesh_bounds(part: Part) -> tuple[float, ...]:
    """FBX 임포트 뒤 기대 메시 경계(cm, 로컬 y 반전)"""
    x0, y0, z0, x1, y1, z1 = part.bounds()
    return (x0 * 100, -y1 * 100, z0 * 100, x1 * 100, -y0 * 100, z1 * 100)


def default_yaml_path() -> Path:
    """저장소 floorplans/dt-space.yaml(이 파일: <저장소>/Test/SourceArt/DTSpace/)"""
    return Path(__file__).resolve().parents[3] / "floorplans" / "dt-space.yaml"
