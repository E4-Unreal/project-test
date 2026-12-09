"""개구부 여닫이 촬영 카메라(순수): 문·창마다 앞뒤 두 면.

- push: 밀려 나가는 쪽(열리는 방향의 반대편)에 서서 열리는 방향을 봄. 부품 이름 좌우와 화면 좌우가 같음(창은 보통 실내)
- pull: 열려 나오는 쪽에 서서 반대 방향을 봄

- 보여야 할 범위: 틀 전체와 열린 문짝·창짝이 쓸고 지나가는 영역을 합친 경계 상자(언리얼 cm). 부품 동작을 Alpha 0~1 로
  몇 단계 계산해 합친다(유리는 붙은 본체와 같이 움직임)
- 거리: 그 상자가 가로 시야각(기본 90°)·세로(16:9) 안에 여유 10 % 를 두고 다 들어오는 최소 거리.
  pull 면은 열린 부품이 카메라 쪽으로 다가오므로 상자가 카메라 앞 0.3 m 보다 가깝지 않게 더 물린다
- 높이·방향: 상자 중심 높이에서 상자 중심을 정면으로 본다(기울임 없음)
- 공간이 모자라면(방 안 카메라가 맞은편 벽 여유를 넘음) 벽 앞 여유까지만 물리고 시야각을 최대 110° 까지 넓힌다.
  그래도 안 들어오면 full=False 와 이유를 남긴다(숨기지 않음)
- 여유 검사: 방 안이면 그 방 벽·기둥·천장·바닥(camera.room_obstacles), 건물 밖이면 슬래브 외곽·벽 바깥면(중심선 ± 두께/2)과
  VIEW_CAMERA.radius 이상
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import parts as P
from .camera import VIEW_CAMERA, room_obstacles
from .motion import _swing_sign, window_open_sign

FOV_DEG = 90.0
MAX_FOV_DEG = 110.0
ASPECT = 16 / 9
FRAME_MARGIN = 0.10
OPEN_GAP_CM = 30.0
ALPHA_STEPS = (0.0, 0.25, 0.5, 0.75, 1.0)
FACES = ("push", "pull")


@dataclass(frozen=True)
class OpeningView:
    """개구부 한 면의 카메라(언리얼 cm·도). screen_box 는 경계 상자를 화면에 투영한 [u0, v0, u1, v1](0~1)"""

    ident: str
    face: str
    eye_ue: tuple[float, float, float]
    yaw: float
    fov: float
    distance_cm: float
    box_ue: tuple[float, ...]
    screen_box: tuple[float, float, float, float]
    room: str | None  # 카메라가 선 방, 건물 밖이면 None
    full: bool
    reason: str = ""


def _rotate(v, axis: dict, deg: float):
    """부품 로컬 점을 축(X 또는 Z)·각도로 돌림(FQuat 와 같은 식)"""
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    x, y, z = v
    if axis.get("X"):
        return (x, y * c - z * s, y * s + z * c)
    if axis.get("Z"):
        return (x * c - y * s, x * s + y * c, z)
    raise ValueError(f"회전축 {axis} 미지원(X 또는 Z)")


def _corners(bounds):
    x0, y0, z0, x1, y1, z1 = bounds
    return [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]


def moving_parts(unit) -> list[str]:
    """움직이는 부품 이름(동작 None 아닌 문짝·창짝, 단위 부품 순서)"""
    return [x.name for x in unit.parts if x.motion["Type"] != "None"]


def swept_box(model, unit, only: set[str] | None = None) -> tuple[float, ...]:
    """개구부 단위의 경계 상자(언리얼 cm): 부품의 Alpha 0~1 자세를 합침.

    only 가 있으면 그 부품과 그 자식(유리)만 합침(고정 틀·칸은 빠짐)
    """
    by_label = {p.label: p for p in model.placements}
    motions = {x.name: x.motion for x in unit.parts}
    pts = []
    for x in unit.parts:
        if only is not None and x.name not in only and x.parent not in only:
            continue
        p = by_label[x.label]
        owner = by_label[p.attach_to] if p.attach_to else p
        motion = motions[x.parent] if x.parent else x.motion
        local = _corners(P.ue_mesh_bounds(model.parts[x.mesh]))
        yaw = math.radians(owner.yaw)
        for alpha in ALPHA_STEPS:
            for c in local:
                q = c
                if motion["Type"] == "Rotate":
                    q = _rotate(q, motion["Axis"], motion["OpenAngleDeg"] * alpha)
                elif motion["Type"] == "Slide":
                    off = motion["OpenOffsetCm"]
                    q = (
                        q[0] + off["X"] * alpha,
                        q[1] + off["Y"] * alpha,
                        q[2] + off["Z"] * alpha,
                    )
                wx = owner.location[0] + q[0] * math.cos(yaw) - q[1] * math.sin(yaw)
                wy = owner.location[1] + q[0] * math.sin(yaw) + q[1] * math.cos(yaw)
                pts.append((wx, wy, owner.location[2] + q[2]))
    if not pts:
        raise ValueError(
            f"개구부 {unit.ident} 상자 계산 실패: 부품 {sorted(only or ())} 없음"
        )
    return tuple(min(q[i] for q in pts) for i in range(3)) + tuple(
        max(q[i] for q in pts) for i in range(3)
    )


def open_direction_ue(model, unit) -> tuple[float, float]:
    """개구부가 열려 나가는 쪽 단위 벡터(언리얼 평면, 원본 y 반전)"""
    o = model.openings[unit.ident]
    wall = model.walls[o.wall]
    nx, ny = wall.left_normal
    s = (
        _swing_sign(o)
        if o.kind == "door"
        else window_open_sign(o, wall, model.rooms[o.room])
    )
    return (nx * s, -ny * s)


def _project(box, center, d, dist, fov):
    """카메라(center + d*dist, -d 를 봄)에서 본 상자 꼭짓점 → (깊이·좌우·위아래) 목록"""
    rx, ry = -d[1], d[0]
    out = []
    for q in _corners(box):
        v = (q[0] - center[0], q[1] - center[1], q[2] - center[2])
        along = v[0] * d[0] + v[1] * d[1]
        out.append((dist - along, v[0] * rx + v[1] * ry, v[2]))
    return out


def _need_distance(box, center, d, fov, gap) -> float:
    th = math.tan(math.radians(fov) / 2)
    tv = th / ASPECT
    need = 0.0
    for depth0, lat, ver in _project(box, center, d, 0.0, fov):
        along = -depth0
        need = max(
            need,
            along + abs(lat) * (1 + FRAME_MARGIN) / th,
            along + abs(ver) * (1 + FRAME_MARGIN) / tv,
            along + gap,
        )
    return need


def _need_fov(box, center, d, dist, gap) -> float | None:
    """거리 dist 에서 상자가 다 들어오는 최소 가로 시야각(도). 상자가 카메라 앞 gap 안에 들면 None"""
    th = 0.0
    for depth, lat, ver in _project(box, center, d, dist, 0.0):
        if depth < gap:
            return None
        th = max(
            th,
            abs(lat) * (1 + FRAME_MARGIN) / depth,
            abs(ver) * (1 + FRAME_MARGIN) * ASPECT / depth,
        )
    return math.degrees(2 * math.atan(th))


def screen_box(box, center, d, dist, fov) -> tuple[float, float, float, float]:
    """상자를 화면에 투영한 [u0, v0, u1, v1](0~1, 왼쪽 위 원점). 카메라 뒤 점이 있으면 화면 전체 밖으로 둔다"""
    th = math.tan(math.radians(fov) / 2)
    tv = th / ASPECT
    us, vs = [], []
    for depth, lat, ver in _project(box, center, d, dist, fov):
        if depth <= 0:
            return (-1.0, -1.0, 2.0, 2.0)
        # 카메라가 -d 를 볼 때 화면 오른쪽 = -r
        us.append(0.5 - lat / (depth * th) / 2)
        vs.append(0.5 - ver / (depth * tv) / 2)
    return (round(min(us), 4), round(min(vs), 4), round(max(us), 4), round(max(vs), 4))


def project_box(view: OpeningView, box) -> tuple[float, float, float, float]:
    """다른 상자를 그 면 카메라 화면에 투영한 [u0, v0, u1, v1](카메라는 view 의 전체 상자 중심·방향·거리)"""
    b = view.box_ue
    center = tuple((b[i] + b[i + 3]) / 2 for i in range(3))
    a = math.radians(view.yaw)
    d = (-math.cos(a), -math.sin(a))  # yaw = atan2(-d.y, -d.x)
    return screen_box(box, center, d, view.distance_cm, view.fov)


def _room_at(model, x_m, y_m) -> str | None:
    return next(
        (
            rid
            for rid, r in model.rooms.items()
            if r.x0 < x_m < r.x1 and r.y0 < y_m < r.y1
        ),
        None,
    )


def _max_inside_distance(model, room: str, center, d) -> float:
    """방 안에서 상자 중심으로부터 d 방향으로 물릴 수 있는 최대 거리(cm, 벽·기둥·천장 여유 반경 지킴)"""
    lo, hi = 0.0, 5000.0
    if _clearance(model, room, _eye(center, d, hi)):
        hi = 0.0
    step = 2.0
    best = None
    dist = step
    while dist <= 5000.0:
        eye = _eye(center, d, dist)
        if _room_at(model, eye[0] / 100, -eye[1] / 100) == room and not _clearance(
            model, room, eye
        ):
            best = dist
        elif best is not None:
            break
        dist += step
    return best if best is not None else lo


def _eye(center, d, dist):
    return (center[0] + d[0] * dist, center[1] + d[1] * dist, center[2])


def _clearance(model, room: str | None, eye_ue) -> list[str]:
    """여유 부족 설명(비면 통과). room 이 None 이면 건물 밖 기준"""
    eye_m = (eye_ue[0] / 100, -eye_ue[1] / 100, eye_ue[2] / 100)
    need = VIEW_CAMERA.radius
    if room is not None:
        got, items = room_obstacles(model.rooms, model.columns, eye_m)
        if got != room:
            return [f"눈 {eye_m} 이 방 {room} 밖"]
        return [
            f"{what}까지 {d:.3f} m < {need:.3f} m"
            for what, d in items
            if d < need - 1e-9
        ]
    return outside_clearance(model, eye_m)


def _rect_dist(px, py, x0, y0, x1, y1) -> float:
    dx = max(x0 - px, 0.0, px - x1)
    dy = max(y0 - py, 0.0, py - y1)
    return math.hypot(dx, dy)


def outside_clearance(model, eye_m) -> list[str]:
    """건물 밖 눈(원본 m): 슬래브 외곽과 모든 벽 바깥면(중심선 ± 두께/2)에서 여유 반경 이상이어야 한다"""
    need = VIEW_CAMERA.radius
    x, y = eye_m[0], eye_m[1]
    out = []
    for w in model.walls.values():
        (ax, ay), (bx, by) = w.start, w.point(w.length)
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        t = (
            max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / length2))
            if length2
            else 0.0
        )
        dist = math.hypot(x - (ax + dx * t), y - (ay + dy * t)) - w.thickness / 2
        if dist < need - 1e-9:
            out.append(f"벽 {w.ident} 바깥면까지 {max(dist, 0.0):.3f} m < {need:.3f} m")
    x0, y0, x1, y1 = footprint(model)
    d = _rect_dist(x, y, x0, y0, x1, y1)
    if d < need - 1e-9:
        out.append(f"건물 외곽까지 {d:.3f} m < {need:.3f} m")
    return out


def footprint(model) -> tuple[float, float, float, float]:
    """건물 외곽(원본 m): 모든 벽 바깥면(중심선 ± 두께/2)의 경계 상자. 직사각형 방만 지원하므로 슬래브 외곽과 같다"""
    xs, ys = [], []
    for w in model.walls.values():
        nx, ny = w.left_normal
        for px, py in (w.start, w.point(w.length)):
            for s in (1, -1):
                xs.append(px + nx * w.thickness / 2 * s)
                ys.append(py + ny * w.thickness / 2 * s)
    return (min(xs), min(ys), max(xs), max(ys))


def face_view(model, unit, face: str, fov: float = FOV_DEG) -> OpeningView:
    """개구부 한 면의 카메라"""
    box = swept_box(model, unit)
    center = tuple((box[i] + box[i + 3]) / 2 for i in range(3))
    od = open_direction_ue(model, unit)
    if face not in FACES:
        raise ValueError(f"개구부 {unit.ident} 면 {face!r} 미지원({'|'.join(FACES)})")
    d = od if face == "pull" else (-od[0], -od[1])
    gap = OPEN_GAP_CM if face == "pull" else 0.0
    dist = _need_distance(box, center, d, fov, gap)
    # 카메라가 선 쪽: 상자에서 d 로 조금 나간 점의 방(없으면 건물 밖)
    half = max(abs(box[3] - box[0]), abs(box[4] - box[1])) / 2
    probe = _eye(center, d, half + 30.0)
    room = _room_at(model, probe[0] / 100, -probe[1] / 100)
    use_fov, full, reason = fov, True, ""
    if room is not None:
        limit = _max_inside_distance(model, room, center, d)
        if limit < dist:
            dist = limit
            need = _need_fov(box, center, d, dist, gap)
            if need is None or need > MAX_FOV_DEG:
                use_fov, full = MAX_FOV_DEG, False
                reason = f"공간 부족: 방 {room} 안 최대 {limit:.0f} cm 에서 {MAX_FOV_DEG:.0f}° 로도 다 안 들어옴"
            else:
                use_fov = max(fov, math.ceil(need * 10) / 10)
    eye = _eye(center, d, dist)
    problems = _clearance(model, room, eye)
    if problems:
        full = False
        reason = "; ".join(filter(None, [reason, *problems]))
    sbox = screen_box(box, center, d, dist, use_fov)
    if full and not (sbox[0] >= 0 and sbox[1] >= 0 and sbox[2] <= 1 and sbox[3] <= 1):
        full, reason = False, f"투영 상자가 화면 밖 {sbox}"
    yaw = math.degrees(math.atan2(-d[1], -d[0]))
    return OpeningView(
        unit.ident,
        face,
        tuple(round(v, 2) + 0.0 for v in eye),
        round(yaw, 4) + 0.0,
        round(use_fov, 2),
        round(dist, 2),
        tuple(round(v, 2) + 0.0 for v in box),
        sbox,
        room,
        full,
        reason,
    )


def opening_views(model, fov: float = FOV_DEG) -> dict[str, dict[str, OpeningView]]:
    """개구부 id → {push, pull} 카메라"""
    return {
        oid: {f: face_view(model, u, f, fov) for f in FACES}
        for oid, u in sorted(model.units.items())
    }
