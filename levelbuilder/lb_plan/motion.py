"""문 swing·창 operation → 열린 자세(언리얼 액터 회전·이동 증분).

- 원본 좌표에서 벽 진행 방향의 왼쪽 법선 쪽이 swing 의 left. double-left 면 두 문짝이 그쪽으로 열림
  (LeafL 반시계 +90°, LeafR −90°, 언리얼 yaw 는 부호 반대)
- 창의 바깥쪽 = 개구부가 속한 방의 윤곽 중심 반대편 벽 법선
  - 위걸이: 아래 가장자리가 바깥쪽으로 25° 기울어짐(언리얼 roll, +roll 이면 아래 가장자리가 원본 왼쪽 법선 쪽)
  - 옆열림: 경첩 반대 가장자리가 바깥쪽으로 30°
  - 미닫이: 맞닿는 쪽으로 칸 폭 절반 이동
"""

from __future__ import annotations

from dataclasses import dataclass

from .floorplan import Opening, Room, Wall

DOOR_OPEN_DEG = 90.0
TOP_HUNG_DEG = 25.0
SIDE_HUNG_DEG = 30.0
COMPASS = {(0, 1): "north", (0, -1): "south", (1, 0): "east", (-1, 0): "west"}


@dataclass(frozen=True)
class Motion:
    """닫힌 자세에 더하는 언리얼 증분: yaw·roll(도), offset(cm, 월드)"""

    yaw: float = 0.0
    roll: float = 0.0
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0)


def compass(vec: tuple[float, float]) -> str:
    """원본 평면 벡터 → 가장 가까운 방위(north|south|east|west)"""
    x, y = vec
    key = (0, 1 if y > 0 else -1) if abs(y) >= abs(x) else (1 if x > 0 else -1, 0)
    return COMPASS[key]


def _swing_sign(opening: Opening) -> int:
    """왼쪽 법선 쪽으로 열리면 +1"""
    if opening.swing == "double-left":
        return 1
    if opening.swing == "double-right":
        return -1
    raise ValueError(
        f"문 {opening.ident} swing {opening.swing!r} 미지원(double-left|double-right)"
    )


def door_open_yaw(opening: Opening, side: str) -> float:
    """문짝 L·R 의 언리얼 yaw 증분"""
    if side not in ("L", "R"):
        raise ValueError(f"문짝 쪽 {side!r} 미지원(L|R)")
    ccw = DOOR_OPEN_DEG * _swing_sign(opening) * (1 if side == "L" else -1)
    return -ccw


def door_open_side(opening: Opening, wall: Wall) -> str:
    """문이 열려 나가는 방위"""
    nx, ny = wall.left_normal
    s = _swing_sign(opening)
    return compass((nx * s, ny * s))


def outward_sign(wall: Wall, room: Room) -> int:
    """방 바깥쪽이 벽 왼쪽 법선 쪽이면 +1"""
    nx, ny = wall.left_normal
    px, py = wall.point(0.0)
    cx, cy = room.center
    inside = (cx - px) * nx + (cy - py) * ny
    if abs(inside) < 1e-9:
        raise ValueError(f"벽 {wall.ident} 위에 방 {room.ident} 중심: 바깥쪽 판정 불가")
    return -1 if inside > 0 else 1


def window_out_side(wall: Wall, room: Room) -> str:
    """창이 열려 나가는 방위(방 바깥쪽)"""
    nx, ny = wall.left_normal
    s = outward_sign(wall, room)
    return compass((nx * s, ny * s))


def sash_open(opening: Opening, cell, wall: Wall, room: Room) -> Motion:
    """창짝 열린 자세(cell: parts.Cell)"""
    out = outward_sign(wall, room)
    if cell.op == "top-hung":
        return Motion(roll=TOP_HUNG_DEG * out)
    if cell.op in ("side-hung-start", "side-hung-end"):
        # start: 창짝이 경첩에서 +x 로 펼침 → 반시계 회전이 왼쪽 법선 쪽. end 는 반대
        spread = 1 if cell.op == "side-hung-start" else -1
        ccw = SIDE_HUNG_DEG * out * spread
        return Motion(yaw=-ccw)
    if cell.op == "sliding":
        cols = opening.operation[cell.row]
        toward = (
            1 if cell.col + 1 < len(cols) and cols[cell.col + 1] == "sliding" else -1
        )
        shift = (cell.x1 - cell.x0) / 2 * toward
        dx, dy = wall.direction
        return Motion(
            offset=(round(dx * shift * 100, 4), round(-dy * shift * 100, 4), 0.0)
        )
    raise ValueError(f"창 {opening.ident} 개폐 방식 {cell.op!r} 열린 자세 없음")
