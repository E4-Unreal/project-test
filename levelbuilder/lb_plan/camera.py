"""카메라 여유 공간 검사(순수): 카메라 눈 둘레 반경 안에 벽·기둥·천장·바닥이 없어야 어느 방향으로 돌려도 벽 너머가 안 보임.

- 반경 = 하우징 반지름(회전축에서 렌즈까지, 돔형 CCTV) + near clip(렌즈 앞 그리지 않는 거리) + 여유
- 촬영 시점(사람 눈높이 카메라)은 엔진 전역 near clip(10 cm)을 쓰므로 하우징 0, near clip 0.10 m
- 나중의 CCTV 는 카메라별 near clip(SceneCapture·CineCamera 의 커스텀 near clip)을 작게 잡아 벽에 붙일 수 있음.
  참고 스펙 ipTIME C500-Outdoor(도면 추정): 돔 반지름 약 44 mm, 벽면에서 돔 중심(회전축 가정) 약 87 mm
"""

from __future__ import annotations

from dataclasses import dataclass

ENGINE_NEAR_CLIP = 0.10  # 엔진 기본 near clip(m)
CLEARANCE_MARGIN = 0.02  # 여유(m, 가정)


@dataclass(frozen=True)
class CameraBody:
    """카메라 몸체: 반경 = housing + near_clip + margin"""

    housing: float = 0.0
    near_clip: float = ENGINE_NEAR_CLIP
    margin: float = CLEARANCE_MARGIN

    @property
    def radius(self) -> float:
        return self.housing + self.near_clip + self.margin


VIEW_CAMERA = CameraBody()  # 촬영 시점(전역 near clip)
# 참고 CCTV(가정): 돔 반지름 0.044, 카메라별 near clip 0.02
CCTV_C500 = CameraBody(housing=0.044, near_clip=0.02)
CCTV_C500_MOUNT = 0.087  # 벽면에서 회전축까지(m, 도면 추정)


def _rect_dist(
    px: float, py: float, x0: float, y0: float, x1: float, y1: float
) -> float:
    """점과 축 정렬 사각형 사이 평면 거리(안이면 0)"""
    dx = max(x0 - px, 0.0, px - x1)
    dy = max(y0 - py, 0.0, py - y1)
    return (dx * dx + dy * dy) ** 0.5


def obstacles(model, eye) -> tuple[str | None, list[tuple[str, float]]]:
    """눈 위치(원본 m) → (들어 있는 방 id, [(대상, 거리 m)]). 방 밖이면 (None, [])"""
    return room_obstacles(model.rooms, model.columns, eye)


def room_obstacles(rooms, columns, eye) -> tuple[str | None, list[tuple[str, float]]]:
    """방·기둥 목록 기준 obstacles(SpaceModel 을 만들기 전 자동 시점 조정에도 씀)"""
    x, y, z = eye
    room = next(
        (rid for rid, r in rooms.items() if r.x0 < x < r.x1 and r.y0 < y < r.y1),
        None,
    )
    if room is None:
        return None, []
    r = rooms[room]
    out = [
        ("서쪽 벽", x - r.x0),
        ("동쪽 벽", r.x1 - x),
        ("남쪽 벽", y - r.y0),
        ("북쪽 벽", r.y1 - y),
        ("바닥", z),
        ("천장", r.ceiling - z),
    ]
    for cid, (x0, y0, x1, y1, top) in columns.items():
        if z < top:
            out.append((f"기둥 {cid}", _rect_dist(x, y, x0, y0, x1, y1)))
    return room, out


NUDGE_STEP = 0.05  # 자동 시점 눈을 방 가운데 쪽으로 옮기는 간격(m)


def nudge_inward(rooms, columns, eye, toward, body: CameraBody = VIEW_CAMERA):
    """자동 시점 눈이 여유 반경을 못 지키면 toward(방 안쪽 점) 쪽으로 NUDGE_STEP 씩 옮겨 처음 통과하는 위치.
    toward 에 닿아도 안 되면 원래 눈(검사가 오류로 알림)"""
    dx, dy = toward[0] - eye[0], toward[1] - eye[1]
    length = (dx * dx + dy * dy) ** 0.5
    steps = int(length / NUDGE_STEP)
    for i in range(steps + 1):
        f = (i * NUDGE_STEP / length) if length else 0.0
        cand = (eye[0] + dx * f, eye[1] + dy * f, eye[2])
        room, items = room_obstacles(rooms, columns, cand)
        if room is not None and all(d >= body.radius - 1e-9 for _, d in items):
            return (round(cand[0], 4), round(cand[1], 4), cand[2])
    return eye


def check_clearance(model, name: str, eye, body: CameraBody = VIEW_CAMERA) -> list[str]:
    """여유 부족 설명 목록(비면 통과)"""
    room, items = obstacles(model, eye)
    if room is None:
        return [f"카메라 {name} 눈 {tuple(eye)} 이 어느 방 안에도 없음"]
    need = body.radius
    return [
        f"카메라 {name} 여유 부족: {what}까지 {dist:.3f} m < {need:.3f} m"
        f"(하우징 {body.housing} + near clip {body.near_clip} + 여유 {body.margin})"
        for what, dist in items
        if dist < need - 1e-9
    ]


def check_captures(model) -> None:
    """모든 실내 촬영 시점(view, 열림 포함) 검사, 하나라도 어기면 ValueError"""
    problems = []
    for c in model.captures:
        if c.kind == "view":
            problems += check_clearance(model, c.name, c.eye)
    if problems:
        raise ValueError("; ".join(problems))
