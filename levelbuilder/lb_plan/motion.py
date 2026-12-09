"""문 swing·창 operation → 열린 자세(언리얼 액터 회전·이동 증분).

- 원본 좌표에서 벽 진행 방향의 왼쪽 법선 쪽이 swing 의 left. double-left 면 두 문짝이 그쪽으로 열림
- 문 단위 로컬 틀은 IFC 와 같음: 열리는 쪽이 로컬 +Y(double-right 는 벽 방향 + 180°, 끝점 원점).
  그래서 swing 과 무관하게 Left(로컬 x 0 경첩)는 반시계 +90°, Right 는 −90°(언리얼 yaw 는 부호 반대)
- 창의 바깥쪽 = 개구부가 속한 방의 윤곽 중심 반대편 벽 법선
  - 위걸이: 아래 가장자리가 바깥쪽으로 25° 기울어짐(언리얼 roll, +roll 이면 아래 가장자리가 원본 왼쪽 법선 쪽)
  - 옆열림: 경첩 반대 가장자리가 바깥쪽으로 30°
  - 미닫이: 맞닿는 쪽으로 끝까지 이동(이웃 미닫이 칸 맑은 폭 − WIN_FRAME/2, 창짝이 반대편 창틀 안쪽 면에 닿음)
  - 각도 기본값은 scene.yaml opening_defaults, 개구부별 open_angle·open_to(창)·open_distance(미닫이)로 덮음
- to_contract: 언리얼 계약(FLevelBuilderMotion: 부품 로컬 축·각도, 로컬 이동) 형식으로 바꿈
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .floorplan import Opening, Room, Wall
from .parts import WIN_FRAME, window_cells
from .scene import OpeningDefaults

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


def door_open_yaw(
    opening: Opening, side: str, defaults: OpeningDefaults | None = None
) -> float:
    """문짝 Left·Right 의 언리얼 yaw 증분(문 단위 로컬 +Y 쪽으로, 각도는 open_angle, 없으면 기본값)"""
    if side not in ("Left", "Right"):
        raise ValueError(f"문짝 위치 {side!r} 미지원(Left|Right)")
    _swing_sign(opening)  # swing 값 검증
    deg = opening.open_angle or (defaults or OpeningDefaults()).door_angle
    ccw = deg * (1 if side == "Left" else -1)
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


def window_open_sign(opening: Opening, wall: Wall, room: Room) -> int:
    """창이 열려 나가는 쪽이 벽 왼쪽 법선 쪽이면 +1(open_to 기본 outside)"""
    out = outward_sign(wall, room)
    return -out if opening.open_to == "inside" else out


def window_out_side(wall: Wall, room: Room, opening: Opening | None = None) -> str:
    """창이 열려 나가는 방위(기본 방 바깥쪽, open_to: inside 면 안쪽)"""
    nx, ny = wall.left_normal
    s = window_open_sign(opening, wall, room) if opening else outward_sign(wall, room)
    return compass((nx * s, ny * s))


def sash_open(
    opening: Opening,
    cell,
    wall: Wall,
    room: Room,
    defaults: OpeningDefaults | None = None,
) -> Motion:
    """창짝 열린 자세(cell: parts.Cell)"""
    d = defaults or OpeningDefaults()
    out = window_open_sign(opening, wall, room)
    if cell.op == "top-hung":
        return Motion(roll=(opening.open_angle or d.top_hung_angle) * out)
    if cell.op in ("side-hung-start", "side-hung-end"):
        # start: 창짝이 경첩에서 +x 로 펼침 → 반시계 회전이 왼쪽 법선 쪽. end 는 반대
        spread = 1 if cell.op == "side-hung-start" else -1
        ccw = (opening.open_angle or d.side_hung_angle) * out * spread
        return Motion(yaw=-ccw)
    if cell.op == "sliding":
        cols = opening.operation[cell.row]
        toward = (
            1 if cell.col + 1 < len(cols) and cols[cell.col + 1] == "sliding" else -1
        )
        distance = opening.open_distance or sliding_travel(opening, cell, toward)
        shift = distance * toward
        dx, dy = wall.direction
        return Motion(
            offset=(round(dx * shift * 100, 4), round(-dy * shift * 100, 4), 0.0)
        )
    raise ValueError(f"창 {opening.ident} 개폐 방식 {cell.op!r} 열린 자세 없음")


def sliding_travel(opening: Opening, cell, toward: int) -> float:
    """미닫이 기본 이동(m): 이동하는 쪽 이웃 미닫이 칸의 맑은 폭 − WIN_FRAME/2.

    - 창짝은 맞닿는 쪽으로 WIN_FRAME/2 겹쳐 있어 이만큼 가면 반대편 창틀 안쪽 면에 닿음(창틀을 파고들지 않음)
    - 끝까지 연 자리 = 상대 창짝의 닫힌 자리
    """
    col = cell.col + toward
    ops = opening.operation[cell.row]
    if not 0 <= col < len(ops) or ops[col] != "sliding":
        raise ValueError(
            f"창 {opening.ident} {cell.row}행 {cell.col}열 미닫이 이동 계산 실패: "
            "이웃 미닫이 칸 없음(open_distance 로 이동 m 지정)"
        )
    other = next(c for c in window_cells(opening) if c.row == cell.row and c.col == col)
    return round(other.x1 - other.x0 - WIN_FRAME / 2, 6)


def to_contract(motion: Motion | None, part_yaw: float) -> dict:
    """열린 자세 증분 → 언리얼 계약 동작(FLevelBuilderMotion, JSON 키 그대로).

    - yaw Δ: 부품 로컬 Z 축 +Δ(FRotator yaw +θ = FQuat(Z, +θ))
    - roll Δ: 부품 로컬 X 축 −Δ(FRotator roll +θ = FQuat(X, −θ)). 부품이 yaw 만 돈 상태라 로컬 X 다
    - offset(월드 cm): 부품 yaw 를 되돌려 로컬 이동으로
    """
    if motion is None or motion == Motion():
        return {"Type": "None"}
    moved = [bool(motion.yaw), bool(motion.roll), any(motion.offset)]
    if sum(moved) != 1:
        raise ValueError(
            f"열린 자세 {motion} 변환 불가: 회전 한 축 또는 이동 하나만 지원"
        )
    if motion.yaw:
        return _rotate((0.0, 0.0, 1.0), motion.yaw)
    if motion.roll:
        return _rotate((1.0, 0.0, 0.0), -motion.roll)
    a = math.radians(-part_yaw)
    dx, dy, dz = motion.offset
    local = (
        round(dx * math.cos(a) - dy * math.sin(a), 4),
        round(dx * math.sin(a) + dy * math.cos(a), 4),
        round(dz, 4),
    )
    return {
        "Type": "Slide",
        "OpenOffsetCm": {"X": local[0] + 0.0, "Y": local[1] + 0.0, "Z": local[2] + 0.0},
    }


def _rotate(axis: tuple[float, float, float], deg: float) -> dict:
    return {
        "Type": "Rotate",
        "Axis": {"X": axis[0], "Y": axis[1], "Z": axis[2]},
        "OpenAngleDeg": round(deg, 4),
    }
