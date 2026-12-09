"""벤치 설정(순수): levelbuilder/bench_defaults.yaml 공용 기본값 + scene.yaml bench: 덮어쓰기 → 검증된 BenchConfig.

- 판(Variant): spNN(내부 해상도 NN %), 이름 있는 판(품질 설정·진단), 또는 '+' 로 이은 조합(sp60+tsr100)
- ini 는 시작 때만 먹는 설정(-ini:Engine 덮어쓰기), cvars 는 시작 뒤 콘솔 명령
- 방·카메라 이름은 [A-Za-z0-9_]+ 만(출력 파일 이름 끝 대조에 씀), 카메라 좌표는 도면 좌표(m)
- body(CCTV 하우징·카메라별 near clip)는 그 액터를 만들 때 열 예정이라 지금은 오류
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml
from lb_plan.scene import SceneConfig

DEFAULTS_PATH = Path(__file__).resolve().parents[1] / "bench_defaults.yaml"
NAME_RE = re.compile(r"^[A-Za-z0-9_]+$")
RES_RE = re.compile(r"^\s*(\d+)x(\d+)\s*$")
SP_RE = re.compile(r"^sp(\d+)$")
SP_RANGE = (10, 200)
RENDER_SECTION = "/Script/Engine.RendererSettings"
# 이름 있는 진단 판: (ini, cvars)
NAMED_VARIANTS: dict[str, tuple[dict, dict]] = {
    "current": ({}, {}),
    "rt_off": ({"r.RayTracing": "False"}, {}),  # 레이 트레이싱 장면 안 만듦
    "vsm_off": ({}, {"r.Shadow.Virtual.Enable": "0"}),  # 가상 그림자 맵 비용
    "shadows_off": ({}, {"r.ShadowQuality": "0"}),  # 그림자 전체 비용
    # 로컬 조명 가상 그림자 맵 부드러운 그림자 광선 수 줄임(이 프로젝트 Epic 값: 광선 8·광선당 표본 4)
    "smrt_low": (
        {},
        {
            "r.Shadow.Virtual.SMRT.RayCountLocal": "3",
            "r.Shadow.Virtual.SMRT.SamplesPerRayLocal": "4",
        },
    ),
    "lumen_off": ({}, {"r.DynamicGlobalIlluminationMethod": "0"}),  # 진단 전용
    "nomb": ({}, {"r.MotionBlurQuality": "0"}),  # 모션 블러 끔
    # 품질 설정 후보(Epic → High 값). 확장성 그룹 명령(sg.*)은 쓰지 않음: 게임이 끝날 때 GameUserSettings.ini 에
    # 저장돼 다음 실행과 사용자 설정까지 바뀜(2026-11-28 bench 로그). 그 단계의 개별 cvar 를 직접 줌
    "smrt4": (
        {},
        {"r.Shadow.Virtual.SMRT.RayCountLocal": "4"},
    ),  # 조명 그림자 광선 8 → 4
    "shadow2": (  # ShadowQuality@2 가 @3 과 다른 값
        {},
        {
            "r.Shadow.CSM.MaxCascades": "4",
            "r.Shadow.MaxResolution": "1024",
            "r.Shadow.RadiusThreshold": "0.04",
            "r.Shadow.DistanceScale": "0.85",
            "r.Shadow.CSM.TransitionScale": "0.8",
            "r.Shadow.PreShadowResolutionFactor": "0.5",
            "r.VolumetricFog.GridPixelSize": "16",
            "r.VolumetricFog.GridSizeZ": "64",
            "r.Shadow.Virtual.MaxPhysicalPages": "2048",
            "r.Shadow.Virtual.ResolutionLodBiasDirectional": "0.0",
            "r.Shadow.Virtual.ResolutionLodBiasDirectionalMoving": "0.0",
            "r.Shadow.Virtual.SMRT.RayCountLocal": "4",
        },
    ),
    "tsr100": (  # AntiAliasingQuality@2 의 TSR 값: 기록 해상도 200 → 100 %
        {},
        {
            "r.TSR.History.ScreenPercentage": "100",
            "r.TSR.History.UpdateQuality": "2",
            "r.TSR.RejectionAntiAliasingQuality": "1",
        },
    ),
    "lrefl2": (  # ReflectionQuality@2 의 반사 값: Lumen 반사 반 해상도·재구성 표본 5 → 3
        {},
        {
            "r.Lumen.Reflections.DownsampleFactor": "2",
            "r.Lumen.Reflections.ScreenSpaceReconstruction.NumSamples": "3",
            "r.Lumen.Reflections.ScreenSpaceReconstruction.MinWeight": "1",
            "r.SSR.Quality": "2",
            "r.SSR.HalfResSceneColor": "1",
        },
    ),
    "megalights": (
        {"r.MegaLights.EnableForProject": "True"},
        {},
    ),  # 많은 그림자 광원을 고정 비용으로
}
_TOP_KEYS = {
    "resolutions",
    "variants",
    "reference",
    "tolerance_pct",
    "eye_z",
    "fps",
    "sequence_start_delay_s",
    "segments",
    "static_times",
    "static_lookup_pitch",
    "rooms",
}
_SEGMENT_KEYS = {"warmup_s", "turn_s", "tilt_s", "tilt_pitch", "settle_s"}
_STATIC_KEYS = {"warmup_s", "soak_s", "cooldown_s"}
_ROOM_KEYS = {"cameras", "turn_eye"}
TURN_DEG = 360.0  # 회전 구간 한 바퀴
_CAMERA_KEYS = {"name", "eye", "at", "fov"}


class ConfigError(ValueError):
    """벤치 설정 오류(어느 키가 왜 틀렸는지 포함)"""


@dataclass(frozen=True)
class Variant:
    """비교 판 하나: 내부 해상도 %(spNN 만), 시작 설정(ini), 콘솔 명령(cvars)"""

    name: str
    screen_percentage: int | None = None
    ini: dict = field(default_factory=dict)
    cvars: dict = field(default_factory=dict)

    @property
    def is_pure_sp(self) -> bool:
        """배율 곡선에 쓰는 순수 spNN 판인지"""
        return bool(SP_RE.match(self.name))

    @staticmethod
    def parse(name: str) -> Variant:
        """'sp70'·'rt_off'·'sp60+tsr100'(조합) → 판. 모르는 판·빈 토큰·중복·같은 설정 충돌은 ConfigError"""
        if "+" not in name:
            return Variant._parse_one(name)
        tokens = name.split("+")
        if any(not t for t in tokens):
            raise ConfigError(f"판 읽기 실패: {name!r} 에 빈 조합 토큰")
        if len(set(tokens)) != len(tokens):
            raise ConfigError(f"판 읽기 실패: {name!r} 에 같은 판 중복")
        parts = [Variant._parse_one(t) for t in tokens]
        sps = [p.screen_percentage for p in parts if p.screen_percentage is not None]
        if len(sps) > 1:
            raise ConfigError(f"판 읽기 실패: {name!r} 에 내부 해상도 판 여러 개")
        ini: dict = {}
        cvars: dict = {}
        for p in parts:
            for target, src, what in ((ini, p.ini, "ini"), (cvars, p.cvars, "cvar")):
                for k, v in src.items():
                    if k in target and target[k] != v:
                        raise ConfigError(
                            f"판 읽기 실패: {name!r} 에서 {what} {k} 가 {target[k]} 와 {v} 로 충돌"
                        )
                    target[k] = v
        return Variant(name, sps[0] if sps else None, ini, cvars)

    @staticmethod
    def _parse_one(name: str) -> Variant:
        m = SP_RE.match(name)
        if m:
            sp = int(m.group(1))
            if not SP_RANGE[0] <= sp <= SP_RANGE[1]:
                raise ConfigError(
                    f"판 읽기 실패: {name} 범위 밖(sp{SP_RANGE[0]}~sp{SP_RANGE[1]})"
                )
            return Variant(name, sp, {}, {"r.ScreenPercentage": str(sp)})
        if name in NAMED_VARIANTS:
            ini, cvars = NAMED_VARIANTS[name]
            return Variant(name, None, dict(ini), dict(cvars))
        raise ConfigError(
            f"판 읽기 실패: 모르는 판 {name!r}(spNN 또는 {sorted(NAMED_VARIANTS)})"
        )


@dataclass(frozen=True)
class Segment:
    """회전 시퀀스 구간: 길이 s, 끝 자세 변화(pitch, yaw 도). 정지 구간은 변화 0"""

    name: str
    duration: float
    d_pitch: float = 0.0
    d_yaw: float = 0.0


@dataclass(frozen=True)
class CameraSpec:
    """지정 카메라(도면 좌표 m). at 을 정면으로 보고, 올려다보기는 같은 눈·yaw 에서 pitch 만 바꿈"""

    name: str
    room: str
    eye: tuple[float, float, float]
    at: tuple[float, float, float]
    fov: float = 90.0


@dataclass(frozen=True)
class RoomBench:
    """방 하나의 벤치 설정. cameras(고정 카메라)가 비면 촬영 시점 또는 방 가운데 자동.

    - turn_eye: 회전 시퀀스 눈 위치(도면 x, y m, 높이는 eye_z). 없으면 방 가운데
    """

    cameras: tuple[CameraSpec, ...] = ()
    turn_eye: tuple[float, float] | None = None


@dataclass(frozen=True)
class BenchConfig:
    """공용 기본값과 공간 설정을 합친 벤치 설정"""

    resolutions: tuple[tuple[int, int], ...]
    variants: tuple[Variant, ...]
    reference: str
    tolerance_pct: float
    eye_z: float
    fps: int
    sequence_start_delay_s: float
    segments: tuple[Segment, ...]
    static_times: dict
    rooms: dict[str, RoomBench]
    static_lookup_pitch: float = 60.0

    @staticmethod
    def load(space_dir: Path, defaults_path: Path = DEFAULTS_PATH) -> BenchConfig:
        """공간 폴더 scene.yaml 의 bench: 와 공용 기본값을 합쳐 검증"""
        with open(defaults_path, encoding="utf-8") as f:
            defaults = yaml.safe_load(f) or {}
        return BenchConfig.from_dicts(defaults, SceneConfig.load(space_dir).bench)

    @staticmethod
    def from_dicts(defaults: dict, override: dict) -> BenchConfig:
        """기본값 dict + 공간 bench dict → BenchConfig(segments·static_times 는 키 단위로 덮어씀)"""
        _unknown(defaults, _TOP_KEYS - {"rooms"}, "bench_defaults.yaml")
        _unknown(override, _TOP_KEYS, "scene.yaml bench")
        doc = {**defaults, **override}
        for key in ("segments", "static_times"):
            doc[key] = {**(defaults.get(key) or {}), **(override.get(key) or {})}
        _unknown(doc["segments"], _SEGMENT_KEYS, "bench.segments")
        _unknown(doc["static_times"], _STATIC_KEYS, "bench.static_times")
        missing = sorted((_TOP_KEYS - {"rooms"}) - set(doc))
        if missing:
            raise ConfigError(f"벤치 설정 읽기 실패: 빠진 키 {missing}")
        variants = tuple(Variant.parse(str(v)) for v in doc["variants"] or [])
        if not variants:
            raise ConfigError("벤치 설정 읽기 실패: variants 가 비어 있음")
        rooms = {
            str(rid): _room(str(rid), rc or {})
            for rid, rc in (doc.get("rooms") or {}).items()
        }
        return BenchConfig(
            resolutions=tuple(parse_res(str(r)) for r in doc["resolutions"]),
            variants=variants,
            reference=str(doc["reference"]),
            tolerance_pct=float(doc["tolerance_pct"]),
            eye_z=float(doc["eye_z"]),
            fps=int(doc["fps"]),
            sequence_start_delay_s=float(doc["sequence_start_delay_s"]),
            segments=build_segments(doc["segments"]),
            static_times={k: float(v) for k, v in doc["static_times"].items()},
            rooms=rooms,
            static_lookup_pitch=float(doc["static_lookup_pitch"]),
        )

    def with_overrides(
        self, variants: str | None = None, resolutions: str | None = None
    ) -> BenchConfig:
        """CLI 덮어쓰기('sp100,sp50', '1280x720')"""
        out = self
        if variants:
            names = [v.strip() for v in variants.split(",") if v.strip()]
            out = replace(out, variants=tuple(Variant.parse(n) for n in names))
        if resolutions:
            out = replace(
                out,
                resolutions=tuple(
                    parse_res(r) for r in resolutions.split(",") if r.strip()
                ),
            )
        return out


def parse_res(text: str) -> tuple[int, int]:
    """'1920x1080' → (1920, 1080)"""
    m = RES_RE.match(text)
    if not m:
        raise ConfigError(f"해상도 읽기 실패: {text!r}(예: 1920x1080)")
    return int(m.group(1)), int(m.group(2))


def res_name(res: tuple[int, int]) -> str:
    """(1920, 1080) → '1920x1080'"""
    return f"{res[0]}x{res[1]}"


def build_segments(p: dict) -> tuple[Segment, ...]:
    """구간 매개변수 → 예열 → 수평 한 바퀴 → 위로 → 위 한 바퀴 → 아래로(2배) → 아래 한 바퀴 → 멈춤.

    - tilt_down 은 2×tilt_s 동안 −2×tilt_pitch(위 자세 +tilt_pitch 에서 아래 자세 −tilt_pitch 로)
    """
    for key in _SEGMENT_KEYS:
        if key not in p:
            raise ConfigError(f"벤치 설정 읽기 실패: segments.{key} 없음")
        if float(p[key]) < 0:
            raise ConfigError(f"벤치 설정 읽기 실패: segments.{key} 음수")
    f = {k: float(v) for k, v in p.items()}
    return (
        Segment("warmup", f["warmup_s"]),
        Segment("level_turn", f["turn_s"], 0.0, TURN_DEG),
        Segment("tilt_up", f["tilt_s"], f["tilt_pitch"], 0.0),
        Segment("up_turn", f["turn_s"], 0.0, TURN_DEG),
        Segment("tilt_down", 2 * f["tilt_s"], -2 * f["tilt_pitch"], 0.0),
        Segment("down_turn", f["turn_s"], 0.0, TURN_DEG),
        Segment("settle", f["settle_s"]),
    )


def _unknown(doc, allowed: set[str], what: str) -> None:
    if not isinstance(doc, dict):
        raise ConfigError(f"벤치 설정 읽기 실패: {what} 가 매핑 아님")
    extra = sorted(set(doc) - allowed)
    if extra:
        raise ConfigError(
            f"벤치 설정 읽기 실패: {what} 에 모르는 키 {extra}(허용 {sorted(allowed)})"
        )


def _name(value, what: str) -> str:
    text = str(value)
    if not NAME_RE.match(text):
        raise ConfigError(
            f"벤치 설정 읽기 실패: {what} {text!r} 는 영문·숫자·밑줄만([A-Za-z0-9_]+)"
        )
    return text


def _vec3(value, what: str) -> tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ConfigError(f"벤치 설정 읽기 실패: {what} 는 숫자 3개 목록")
    return (float(value[0]), float(value[1]), float(value[2]))


def _room(rid: str, rc: dict) -> RoomBench:
    _name(rid, "방 이름")
    if isinstance(rc, dict) and "sequence_camera" in rc:
        raise ConfigError(
            f"벤치 설정 읽기 실패: bench.rooms.{rid}.sequence_camera 는 없어진 키"
            "(회전은 방 가운데: 다른 자리는 turn_eye: [x, y] 로 바꿈)"
        )
    _unknown(rc, _ROOM_KEYS, f"bench.rooms.{rid}")
    cams = []
    for c in rc.get("cameras") or []:
        if isinstance(c, dict) and "body" in c:
            raise ConfigError(
                f"벤치 설정 읽기 실패: bench.rooms.{rid} 카메라 body 미지원"
                "(카메라별 near clip 을 적용하는 CCTV 액터가 아직 없음, 지우고 다시 실행)"
            )
        _unknown(c, _CAMERA_KEYS, f"bench.rooms.{rid}.cameras")
        if "name" not in c or "eye" not in c or "at" not in c:
            raise ConfigError(
                f"벤치 설정 읽기 실패: bench.rooms.{rid}.cameras 항목에 name·eye·at 필요"
            )
        name = _name(c["name"], f"bench.rooms.{rid} 카메라 이름")
        cams.append(
            CameraSpec(
                name=name,
                room=rid,
                eye=_vec3(c["eye"], f"bench.rooms.{rid}.{name}.eye"),
                at=_vec3(c["at"], f"bench.rooms.{rid}.{name}.at"),
                fov=float(c.get("fov", 90.0)),
            )
        )
    names = [c.name for c in cams]
    if len(names) != len(set(names)):
        raise ConfigError(
            f"벤치 설정 읽기 실패: bench.rooms.{rid} 카메라 이름 중복 {names}"
        )
    turn_eye = rc.get("turn_eye")
    if turn_eye is not None:
        if (
            not isinstance(turn_eye, (list, tuple))
            or len(turn_eye) != 2
            or not all(
                isinstance(v, (int, float)) and not isinstance(v, bool)
                for v in turn_eye
            )
        ):
            raise ConfigError(
                f"벤치 설정 읽기 실패: bench.rooms.{rid}.turn_eye 는 숫자 2개 목록 [x, y](m, 높이는 eye_z)"
            )
        turn_eye = (float(turn_eye[0]), float(turn_eye[1]))
    return RoomBench(tuple(cams), turn_eye)
