"""부품(메시) 형상: 축 정렬 상자 조립(벽·문·창·LED·바닥·천장·기둥)과 메시 이름 규칙.

- 창호 치수 상수는 가정값(다음 계획에서 창호 spec 으로 이동 예정)
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, replace

from .coords import EPS
from .floorplan import Opening, Wall

SLAB_THICKNESS = 0.2  # 가정
# 천장 덩어리 두께(천장 속 공간 포함, 가정). 석고보드 한 장(9.5 mm)은 Lumen 거리장에 잡히지 않아 빛이 샘
CEILING_THICKNESS = 0.2
DOOR_FRAME_FACE = 0.05  # 문틀 정면 폭, 가정
DOOR_FRAME_PROTRUDE = 0.01  # 벽면 밖으로 나온 문틀 두께(한쪽), 가정
DOOR_LEAF_THICKNESS = 0.04  # 가정
WIN_FRAME = 0.05  # 창틀 단면 50×50 mm, 가정
SASH_FACE = 0.04  # 창짝 틀 정면 폭, 가정
SASH_DEPTH = 0.04
SLIDING_DEPTH = 0.025  # 미닫이 레일 깊이(두 창짝이 ±12.5 mm 엇갈림)
GLASS = 0.006
# 문짝 세부(문짝 로컬, 경첩에서 잰 거리): 세로 비전 유리·레버 손잡이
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
SLOTS = (
    SLOT_WALL,
    SLOT_FLOOR,
    SLOT_CEILING,
    SLOT_DOOR,
    SLOT_FRAME_DARK,
    SLOT_FRAME_WHITE,
    SLOT_GLASS,
    SLOT_METAL,
    SLOT_LED_HOUSING,
    SLOT_EMISSIVE,
)


@dataclass(frozen=True)
class Box:
    """메시 로컬 축 정렬 상자(m), 늘 닫힌 6면"""

    x0: float
    y0: float
    z0: float
    x1: float
    y1: float
    z1: float
    slot: str

    def __post_init__(self) -> None:
        if (
            self.x1 - self.x0 <= EPS
            or self.y1 - self.y0 <= EPS
            or self.z1 - self.z0 <= EPS
        ):
            raise ValueError(f"상자 크기 오류: {self}")


@dataclass(frozen=True)
class PartMesh:
    """모델링할 메시 하나(원점=피벗)"""

    name: str
    kind: str
    boxes: tuple[Box, ...]
    collision: str  # complex | box | none
    nanite: bool = False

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


def split_glass(part: PartMesh) -> tuple[PartMesh, PartMesh | None]:
    """유리 상자를 <부품>_Glass(Nanite 끔)로 떼고 본체는 Nanite 켬(반투명 재질은 Nanite 불가).

    - 유리 충돌: 본체가 복잡 충돌(틀 고정 유리)이면 복잡 충돌, 상자 충돌(문짝·창짝)이면 본체 상자가 덮으므로 없음
    """
    glass = tuple(b for b in part.boxes if b.slot == SLOT_GLASS)
    if not glass:
        return replace(part, nanite=True), None
    body = tuple(b for b in part.boxes if b.slot != SLOT_GLASS)
    if not body:
        raise ValueError(f"메시 {part.name} 유리 분리 실패: 유리만 있는 부품")
    collision = "complex" if part.collision == "complex" else "none"
    return (
        replace(part, boxes=body, nanite=True),
        PartMesh(f"{part.name}_Glass", "glass", glass, collision, nanite=False),
    )


def ue_mesh_bounds(part: PartMesh) -> tuple[float, ...]:
    """FBX 임포트 뒤 기대 메시 경계(cm, 로컬 y 반전)"""
    x0, y0, z0, x1, y1, z1 = part.bounds()
    return (x0 * 100, -y1 * 100, z0 * 100, x1 * 100, -y0 * 100, z1 * 100)


def mm(v: float) -> int:
    """m → 정수 mm(이름용)"""
    return round(v * 1000)


# --- 이름 ---------------------------------------------------------------------------
# 문짝 위치: IFC 처럼 열리는 쪽(문 로컬 +Y)을 보고 좌우. Left = 로컬 x 0 경첩, Right = 로컬 x 폭 경첩
DOOR_PANELS = ("Left", "Right")
# 창 칸 위치(IFC PanelPosition): 행은 아래부터, 열은 실내에서 바깥을 본 왼쪽부터. 넷 이상인 축은 Row1…·Col1…
ROW_NAMES = {2: ("Bottom", "Top"), 3: ("Bottom", "Middle", "Top")}
COL_NAMES = {2: ("Left", "Right"), 3: ("Left", "Middle", "Right")}


def _axis_name(i: int, n: int, names: dict, prefix: str) -> str | None:
    if n == 1:
        return None
    return names[n][i] if n in names else f"{prefix}{i + 1}"


def window_panel_name(o: Opening, cell: Cell, col0_right: bool) -> str:
    """창 칸 이름(IFC 위치): <행>_<열>, 한 칸뿐인 축은 빼고 1×1 은 Middle.

    - col0_right: 실내에서 바깥을 볼 때 열 0(벽 시작 쪽)이 오른쪽(바깥이 벽 오른쪽 법선 쪽)
    """
    n_rows, n_cols = len(o.rows), len(o.cols)
    col = n_cols - 1 - cell.col if col0_right else cell.col
    names = [
        _axis_name(cell.row, n_rows, ROW_NAMES, "Row"),
        _axis_name(col, n_cols, COL_NAMES, "Col"),
    ]
    return "_".join(x for x in names if x) or "Middle"


class AssetNames:
    """메시 이름 규칙 SM_<prefix>_…"""

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix

    def __call__(self, *parts: str) -> str:
        return "_".join(("SM", self.prefix, *parts))

    def door_frame(self, o: Opening) -> str:
        return self("DoorFrame", f"{mm(o.width)}x{mm(o.height)}")

    def door_panel(self, width: float, height: float, side: str) -> str:
        """문짝 이름에 치수(mm)를 넣어 한 공간의 다른 크기 문과 겹치지 않게(side: Left|Right)"""
        if side not in DOOR_PANELS:
            raise ValueError(f"문짝 위치 {side!r} 미지원({'|'.join(DOOR_PANELS)})")
        return self("DoorPanel", f"{mm(width)}x{mm(height)}", side)

    def window_frame(self, o: Opening) -> str:
        return self("Window", o.ident, "Frame")

    def window_panel(self, o: Opening, name: str) -> str:
        """창짝 이름(name: window_panel_name 의 IFC 칸 위치)"""
        return self("Window", o.ident, name)

    def led(self, size: tuple[float, float, float]) -> str:
        return self("LEDPanel", f"{mm(size[0])}x{mm(size[1])}")


# --- 벽 ------------------------------------------------------------------------------
def wall_boxes(wall: Wall, openings: list[Opening]) -> tuple[Box, ...]:
    """개구부 좌우·위·아래를 상자로 나눈 벽(로컬 x=벽 방향, y=두께 중심, z=바닥)"""
    t2 = wall.thickness / 2
    cuts = sorted(
        {0.0, wall.length, *[o.along0 for o in openings], *[o.along1 for o in openings]}
    )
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


# --- 문 ------------------------------------------------------------------------------
def door_frame_boxes(o: Opening, wall_t: float) -> tuple[Box, ...]:
    """문틀(개구부 시작 원점)"""
    f = DOOR_FRAME_FACE
    d = wall_t / 2 + DOOR_FRAME_PROTRUDE
    return (
        Box(0.0, -d, 0.0, f, d, o.height, SLOT_DOOR),
        Box(o.width - f, -d, 0.0, o.width, d, o.height, SLOT_DOOR),
        Box(f, -d, o.height - f, o.width - f, d, o.height, SLOT_DOOR),
    )


def leaf_boxes(leaf_w: float, leaf_h: float, sign: int, glass: bool) -> tuple[Box, ...]:
    """문짝(경첩 축 원점, sign=+1 이면 +x 로, -1 이면 -x 로 펼침)"""
    t2 = DOOR_LEAF_THICKNESS / 2

    def bx(
        a: float, b: float, z0: float, z1: float, y0=-t2, y1=t2, slot=SLOT_DOOR
    ) -> Box:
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
        boxes.append(
            bx(
                hx - 0.025,
                hx + 0.025,
                HANDLE_Z - 0.04,
                HANDLE_Z + 0.04,
                *sorted((face * y_in, face * y_mid)),
                SLOT_METAL,
            )
        )
        boxes.append(
            bx(
                hx - 0.01,
                hx + 0.01,
                HANDLE_Z - 0.01,
                HANDLE_Z + 0.01,
                *sorted((face * y_in, face * y_out)),
                SLOT_METAL,
            )
        )
        boxes.append(
            bx(
                hx - 0.13,
                hx + 0.01,
                HANDLE_Z - 0.01,
                HANDLE_Z + 0.01,
                *sorted((face * (y_out - 0.02), face * y_out)),
                SLOT_METAL,
            )
        )
    return tuple(boxes)


# --- 창 ------------------------------------------------------------------------------
@dataclass(frozen=True)
class Cell:
    """창 칸 하나(틀 로컬 맑은 범위)"""

    row: int
    col: int
    op: str
    x0: float
    x1: float
    z0: float
    z1: float


def _edges(sizes: tuple[float, ...]) -> list[float]:
    out = [0.0]
    for s in sizes:
        out.append(out[-1] + s)
    return out


def window_cells(o: Opening) -> list[Cell]:
    """칸별 맑은 범위. 미닫이끼리 맞닿은 곳은 중간틀 없음"""
    xs, zs = _edges(o.cols), _edges(o.rows)
    cells = []
    for r in range(len(o.rows)):
        for c in range(len(o.cols)):
            op = o.operation[r][c]
            left_pair = c > 0 and op == "sliding" and o.operation[r][c - 1] == "sliding"
            right_pair = (
                c + 1 < len(o.cols)
                and op == "sliding"
                and o.operation[r][c + 1] == "sliding"
            )
            x0 = xs[c] + (
                WIN_FRAME if c == 0 else (0.0 if left_pair else WIN_FRAME / 2)
            )
            x1 = xs[c + 1] - (
                WIN_FRAME
                if c + 1 == len(o.cols)
                else (0.0 if right_pair else WIN_FRAME / 2)
            )
            z0 = zs[r] + (WIN_FRAME if r == 0 else WIN_FRAME / 2)
            z1 = zs[r + 1] - (WIN_FRAME if r + 1 == len(o.rows) else WIN_FRAME / 2)
            cells.append(Cell(r, c, op, x0, x1, z0, z1))
    return cells


def window_frame_boxes(o: Opening, slot: str) -> tuple[Box, ...]:
    """창틀 + 중간틀 + 고정 칸 유리(개구부 시작·창대 원점)"""
    f, d = WIN_FRAME, WIN_FRAME / 2
    w, h = o.width, o.height
    boxes = [
        Box(0.0, -d, 0.0, w, d, f, slot),
        Box(0.0, -d, h - f, w, d, h, slot),
        Box(0.0, -d, f, f, d, h - f, slot),
        Box(w - f, -d, f, w, d, h - f, slot),
    ]
    zs, xs = _edges(o.rows), _edges(o.cols)
    for z in zs[1:-1]:  # 가로 중간틀
        boxes.append(Box(f, -d, z - f / 2, w - f, d, z + f / 2, slot))
    for r in range(len(o.rows)):
        rz0 = zs[r] + (f if r == 0 else f / 2)
        rz1 = zs[r + 1] - (f if r + 1 == len(o.rows) else f / 2)
        for c in range(1, len(o.cols)):
            if o.operation[r][c - 1] == "sliding" and o.operation[r][c] == "sliding":
                continue
            boxes.append(Box(xs[c] - f / 2, -d, rz0, xs[c] + f / 2, d, rz1, slot))
    for cell in window_cells(o):
        if cell.op == "fixed":
            boxes.append(
                Box(
                    cell.x0,
                    -GLASS / 2,
                    cell.z0,
                    cell.x1,
                    GLASS / 2,
                    cell.z1,
                    SLOT_GLASS,
                )
            )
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


def sash_boxes(o: Opening, cell: Cell, slot: str) -> tuple[Box, ...]:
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


# --- 기타 ----------------------------------------------------------------------------
def led_boxes(size: tuple[float, float, float]) -> tuple[Box, ...]:
    """천장 평판등(아래로 lz 두께, 발광면은 그 아래 2 mm)"""
    lx, ly, lz = size
    return (
        Box(-lx / 2, -ly / 2, -lz, lx / 2, ly / 2, 0.0, SLOT_LED_HOUSING),
        Box(
            -lx / 2 + 0.02,
            -ly / 2 + 0.02,
            -lz - 0.002,
            lx / 2 - 0.02,
            ly / 2 - 0.02,
            -lz,
            SLOT_EMISSIVE,
        ),
    )


def floor_boxes(w: float, d: float) -> tuple[Box, ...]:
    return (Box(0, 0, -SLAB_THICKNESS, w, d, 0, SLOT_FLOOR),)


def ceiling_boxes(w: float, d: float) -> tuple[Box, ...]:
    """천장고 높이(원점)에서 위로 CEILING_THICKNESS 두께의 닫힌 상자(아래면 = 실측 천장고)"""
    return (Box(0, 0, 0, w, d, CEILING_THICKNESS, SLOT_CEILING),)


def column_boxes(sx: float, sy: float, h: float) -> tuple[Box, ...]:
    return (Box(-sx / 2, -sy / 2, 0, sx / 2, sy / 2, h, SLOT_WALL),)
