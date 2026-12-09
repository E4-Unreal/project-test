"""벤치 계획(순수): 공간 모델 + BenchConfig → 방별 카메라·시퀀스 키·에셋 경로(에디터와 실행기가 같이 읽는 JSON).

- 고정 카메라: 설정의 cameras, 없으면 그 방 첫 실내 촬영 시점(view, 열림 아님), 그것도 없으면 방 가운데 eye_z 에서 긴 축 방향.
  카메라마다 정면(at)·올려다보기(static_lookup_pitch) 한 쌍
- 회전 시퀀스: 방마다 하나, 방 가운데(또는 turn_eye) 눈높이 eye_z·시야각 90°, 긴 축 방향에서 시작해 수평·위·아래 한 바퀴씩.
  키는 회전 구간마다 90° 간격(오일러 원값 LINEAR 보간이라 한 번에 360° 키 둘을 걸면 제자리 정지·역회전)
- 좌표: 설정은 도면 좌표(m), 계획은 UE 좌표(cm)·UE 각도. 각도는 변환 뒤 좌표로 구함(Y 축 반전)
- 여유 검사: AutomatedPerfTestStaticCamera 는 전역 near clip 으로 그려서 VIEW_CAMERA 반경으로만 검사
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass

from lb_plan.camera import VIEW_CAMERA, room_obstacles
from lb_plan.coords import to_ue

from .config import BenchConfig, CameraSpec, ConfigError

KEY_STEP_DEG = 90.0  # 회전 키 간격(도)
TURN_FOV = 90.0
from .opening import opening_plans, room_markers

PLAYER_START_Z = (
    -5000.0
)  # 벤치 맵 PlayerStart 높이(cm, 슬래브 아래: 기본 폰이 안 보이게)
SPACES_ROOT = "/Game/Spaces"


@dataclass(frozen=True)
class PlanCamera:
    """고정 카메라 하나(UE 좌표 cm·각도 도). label = <방>_<카메라>_<front|lookup>"""

    label: str
    room: str
    kind: str
    eye_ue: tuple[float, float, float]
    pitch: float
    yaw: float
    fov: float


def aim(eye_ue, at_ue) -> tuple[float, float]:
    """UE 좌표 두 점 → (pitch, yaw) 도"""
    dx, dy, dz = at_ue[0] - eye_ue[0], at_ue[1] - eye_ue[1], at_ue[2] - eye_ue[2]
    return (
        math.degrees(math.atan2(dz, math.hypot(dx, dy))),
        math.degrees(math.atan2(dy, dx)),
    )


def _in_room(r, eye) -> bool:
    return r.x0 <= eye[0] <= r.x1 and r.y0 <= eye[1] <= r.y1


def default_camera(model, rid: str, eye_z: float) -> CameraSpec:
    """지정 카메라 없는 방: 첫 실내 촬영 시점, 없으면 방 가운데에서 긴 축 방향"""
    r = model.rooms[rid]
    for c in model.captures:
        if c.kind == "view" and not c.open and c.eye and _in_room(r, c.eye):
            return CameraSpec("view", rid, tuple(c.eye), tuple(c.at), float(c.fov))
    cx, cy = r.center
    long_x = (r.x1 - r.x0) >= (r.y1 - r.y0)
    at = (r.x1, cy, eye_z) if long_x else (cx, r.y1, eye_z)
    return CameraSpec("center", rid, (cx, cy, eye_z), at, 90.0)


def clearance_problems(model, cam: CameraSpec) -> list[str]:
    """카메라 눈이 그 방 안이고 벽·기둥·천장·바닥에서 여유 반경 이상인지(비면 통과)"""
    room, items = room_obstacles(model.rooms, model.columns, cam.eye)
    if room != cam.room:
        return [f"카메라 {cam.room}.{cam.name} 눈 {cam.eye} 이 방 {cam.room} 안에 없음"]
    need = VIEW_CAMERA.radius
    return [
        f"카메라 {cam.room}.{cam.name} 여유 부족: {what}까지 {d:.3f} m < {need:.3f} m"
        for what, d in items
        if d < need - 1e-9
    ]


def sequence_keys(config: BenchConfig) -> tuple[list, dict, int]:
    """[프레임, pitch 누적, yaw 누적] 키(구간 안은 KEY_STEP_DEG 간격), 구간 범위 {이름: [시작 s, 끝 s]}, 전체 프레임"""
    t, pitch, yaw = 0.0, 0.0, 0.0
    keys = [[0, 0.0, 0.0]]
    ranges = {}
    for s in config.segments:
        ranges[s.name] = [round(t, 4), round(t + s.duration, 4)]
        steps = max(
            1, math.ceil(max(abs(s.d_pitch), abs(s.d_yaw)) / KEY_STEP_DEG - 1e-9)
        )
        for i in range(1, steps + 1):
            k = i / steps
            keys.append(
                [
                    round((t + s.duration * k) * config.fps),
                    _r(pitch + s.d_pitch * k),
                    _r(yaw + s.d_yaw * k),
                ]
            )
        t += s.duration
        pitch += s.d_pitch
        yaw += s.d_yaw
    return keys, ranges, round(t * config.fps)


def turn_camera(model, rid: str, config: BenchConfig) -> tuple[str, CameraSpec]:
    """회전 시퀀스 카메라: (출처 center|turn_eye, 카메라). 긴 축 방향을 봄"""
    r = model.rooms[rid]
    rb = config.rooms.get(rid)
    source, (x, y) = (
        ("turn_eye", rb.turn_eye) if rb and rb.turn_eye else ("center", r.center)
    )
    long_x = (r.x1 - r.x0) >= (r.y1 - r.y0)
    z = config.eye_z
    at = (x + 1.0, y, z) if long_x else (x, y + 1.0, z)
    return source, CameraSpec("turn", rid, (x, y, z), at, TURN_FOV)


def _r(v: float) -> float:
    return round(v + 0.0, 4)


@dataclass(frozen=True)
class BenchPlan:
    """공간 하나의 벤치 계획"""

    space_id: str
    asset: str
    map: str
    source_map: str
    folder: str
    rooms: dict
    cameras: tuple[PlanCamera, ...]
    config: BenchConfig
    openings: dict  # 개구부 id → 여닫이 시퀀스 계획(lb_bench/opening.py)

    @staticmethod
    def from_model(model, config: BenchConfig) -> BenchPlan:
        """모델(방·기둥·촬영 시점) + 설정 → 계획. 카메라 이름·위치·여유가 틀리면 ConfigError"""
        unknown = sorted(set(config.rooms) - set(model.rooms))
        if unknown:
            raise ConfigError(
                f"벤치 설정 읽기 실패: bench.rooms 에 도면에 없는 방 {unknown}(있는 방 {sorted(model.rooms)})"
            )
        asset = model.config.asset_name
        folder = f"{SPACES_ROOT}/{asset}/Bench"
        _, ranges, _ = sequence_keys(config)
        lookup = config.static_lookup_pitch
        rooms, cameras, problems = {}, [], []
        for rid in sorted(model.rooms):
            rb = config.rooms.get(rid)
            specs = list(rb.cameras) if rb and rb.cameras else []
            if not specs:
                specs = [default_camera(model, rid, config.eye_z)]
            for cam in specs:
                problems += clearance_problems(model, cam)
                eye = to_ue(*cam.eye)
                pitch, yaw = aim(eye, to_ue(*cam.at))
                for kind, p in (("front", pitch), ("lookup", lookup)):
                    cameras.append(
                        PlanCamera(
                            f"{rid}_{cam.name}_{kind}",
                            rid,
                            kind,
                            eye,
                            _r(p),
                            _r(yaw),
                            cam.fov,
                        )
                    )
            source, turn = turn_camera(model, rid, config)
            blocked = clearance_problems(model, turn)
            if blocked:
                problems.append(
                    f"방 {rid} 회전 눈({source}) 막힘: {'; '.join(blocked)}"
                    f"(scene.yaml bench.rooms.{rid}.turn_eye: [x, y] 로 옮김)"
                )
            eye = to_ue(*turn.eye)
            pitch, yaw = aim(eye, to_ue(*turn.at))
            rooms[rid] = {
                "sequence": f"{folder}/LS_{asset}_Bench_{rid}",
                "camera": source,
                "eye_ue": list(eye),
                "pitch": _r(pitch),
                "yaw": _r(yaw),
                "fov": turn.fov,
                "segments_s": ranges,
                "markers": room_markers(ranges),
            }
        if problems:
            raise ConfigError("; ".join(problems))
        return BenchPlan(
            space_id=model.config.space_id,
            asset=asset,
            map=f"{folder}/L_{asset}_Bench",
            source_map=f"{SPACES_ROOT}/{asset}/Maps/L_{asset}",
            folder=folder,
            rooms=rooms,
            cameras=tuple(cameras),
            config=config,
            openings=opening_plans(model, folder),
        )

    def to_json(self) -> dict:
        """에디터 스크립트·실행기가 읽는 계획 JSON(판·해상도는 넣지 않음: resume 때 판을 더해도 계획 해시 유지)"""
        keys, _, total = sequence_keys(self.config)
        return {
            "space_id": self.space_id,
            "asset": self.asset,
            "map": self.map,
            "source_map": self.source_map,
            "folder": self.folder,
            "fps": self.config.fps,
            "total_frames": total,
            "keys": keys,
            "player_start_z": PLAYER_START_Z,
            "sequence_start_delay_s": self.config.sequence_start_delay_s,
            "static_times": self.config.static_times,
            "rooms": self.rooms,
            "cameras": [{**asdict(c), "eye_ue": list(c.eye_ue)} for c in self.cameras],
            "openings": self.openings,
        }


def plan_hash(plan_json: dict) -> str:
    """계획 JSON 의 내용 해시(키 정렬): resume 때 설정이 바뀌었는지 확인"""
    text = json.dumps(plan_json, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
