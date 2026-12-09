"""공간별 설정(scene.yaml) 읽기·검증과 기본값.

- 없으면 기본값: 방 폴더 <방 id>_<도면 name>, 조명 없음, 외벽 없음, 환경 해 10000 lux·실내 EV100 9.5,
  촬영은 방마다 자동 시점 + 위 시점(천장 숨김) + 열림 미리보기
- captures.hide: 그 시점에서 숨길 토글 그룹 목록(lb_plan/groups.py), 모르는 그룹은 오류
- opening_defaults: 열림 각도 기본값(도). 문 90, 위걸이 25, 옆열림 30. 개구부별 값은 floorplan.yaml open_angle
- level_builder: 문·창 BP 의 부모 클래스·구현 컴포넌트(언리얼 클래스 경로). 비면 플러그인 설정. 개구부별 parent·component
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .groups import GROUPS

SUN_LUX = 10000.0
INDOOR_EV100 = 9.5
TOP_EV100 = 11.5
DEFAULT_FOV = 90.0
_ASSET_RE = re.compile(r"^[A-Z][A-Za-z0-9]*$")
_ROOM_KEYS = {"folder", "lights"}
_TOP_KEYS = {
    "schema_version",
    "asset_name",
    "rooms",
    "opening_rooms",
    "exterior_walls",
    "lights",
    "environment",
    "captures",
    "bench",  # 벤치 설정: 원문 dict 그대로 넘기고 검증은 lb_bench.config
    "opening_defaults",
    "level_builder",
}
_OPENING_DEFAULT_KEYS = {"door_angle", "top_hung_angle", "side_hung_angle"}
_LEVEL_BUILDER_KEYS = {"door_parent", "window_parent", "opening_component"}
DOOR_OPEN_DEG = 90.0
TOP_HUNG_DEG = 25.0
SIDE_HUNG_DEG = 30.0
_CAPTURE_KEYS = {"name", "kind", "eye", "at", "fov", "ev100", "open", "hide"}


@dataclass(frozen=True)
class Capture:
    """촬영 시점 하나(원본 좌표 m). kind=top 이면 슬래브 위에서 내려다봄, hide 는 숨길 토글 그룹"""

    name: str
    kind: str = "view"  # view | top
    eye: tuple[float, float, float] | None = None
    at: tuple[float, float, float] | None = None
    fov: float = DEFAULT_FOV
    ev100: float | None = None
    open: bool = False
    hide: tuple[str, ...] = ()


@dataclass(frozen=True)
class RoomConfig:
    folder: str | None = None
    grid: tuple[int, int] | None = None


@dataclass(frozen=True)
class OpeningDefaults:
    """열림 각도 기본값(도). 0 보다 크고 180 이하"""

    door_angle: float = DOOR_OPEN_DEG
    top_hung_angle: float = TOP_HUNG_DEG
    side_hung_angle: float = SIDE_HUNG_DEG


@dataclass(frozen=True)
class LevelBuilderClasses:
    """문·창 BP 클래스 설정(언리얼 클래스 경로, 빈 문자열이면 플러그인 설정)"""

    door_parent: str = ""
    window_parent: str = ""
    opening_component: str = ""


def check_angle(value, what: str) -> float:
    """열림 각도 검증: 0 < 각도 ≤ 180"""
    a = float(value)
    if not 0.0 < a <= 180.0:
        raise ValueError(
            f"{what} {a} 범위 밖: 0 보다 크고 180 이하로 지정(방향은 swing·open_to 로 정함)"
        )
    return a


@dataclass(frozen=True)
class SceneConfig:
    """scene.yaml 내용(없으면 기본값)"""

    space_id: str
    asset_name: str
    rooms: dict[str, RoomConfig] = field(default_factory=dict)
    opening_rooms: dict[str, str] = field(default_factory=dict)
    exterior_walls: tuple[str, ...] = ()
    light_size: tuple[float, float, float] | None = None
    light_lumens: float | None = None
    sun_lux: float = SUN_LUX
    indoor_ev100: float = INDOOR_EV100
    captures: tuple[Capture, ...] | None = None  # None 이면 자동 시점
    bench: dict = field(
        default_factory=dict
    )  # scene.yaml bench: 원문(검증은 lb_bench.config)
    opening_defaults: OpeningDefaults = field(default_factory=OpeningDefaults)
    level_builder: LevelBuilderClasses = field(default_factory=LevelBuilderClasses)

    @staticmethod
    def load(space_dir: Path) -> SceneConfig:
        """공간 폴더의 scene.yaml(없으면 기본값)"""
        space_dir = Path(space_dir)
        path = space_dir / "scene.yaml"
        doc = {}
        if path.is_file():
            with open(path, encoding="utf-8") as f:
                doc = yaml.safe_load(f) or {}
        return parse_scene(space_dir.name, doc, str(path))


def asset_name_from_id(space_id: str) -> str:
    """공간 id → PascalCase(lab-room → LabRoom)"""
    words = [w for w in re.split(r"[^A-Za-z0-9]+", space_id) if w]
    name = "".join(w[:1].upper() + w[1:] for w in words)
    if not name or not name[0].isalpha():
        raise ValueError(
            f"asset_name 만들기 실패: 공간 id {space_id!r} 에서 영문 이름 불가, scene.yaml asset_name 지정 필요"
        )
    return name


def _vec(value, n: int, what: str, src: str) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)) or len(value) != n:
        raise ValueError(f"scene 읽기 실패: {what} 는 숫자 {n}개 목록 ({src})")
    return tuple(float(v) for v in value)


def _unknown(keys, allowed: set[str], what: str, src: str) -> None:
    extra = sorted(set(keys) - allowed)
    if extra:
        raise ValueError(
            f"scene 읽기 실패: {what} 에 모르는 키 {extra}(허용 {sorted(allowed)}) ({src})"
        )


def parse_scene(space_id: str, doc: dict, src: str = "scene.yaml") -> SceneConfig:
    """scene.yaml dict → SceneConfig(검증 포함)"""
    if not isinstance(doc, dict):
        raise TypeError(f"scene 읽기 실패: 최상위가 매핑 아님 ({src})")
    _unknown(doc, _TOP_KEYS, "최상위", src)
    if doc and doc.get("schema_version") != 1:
        raise ValueError(f"scene 읽기 실패: schema_version 1 아님 ({src})")
    asset = doc.get("asset_name") or asset_name_from_id(space_id)
    if not _ASSET_RE.match(asset):
        raise ValueError(
            f"scene 읽기 실패: asset_name {asset!r} 는 영문 대문자로 시작하는 영숫자만 ({src})"
        )
    rooms = {}
    for rid, rc in (doc.get("rooms") or {}).items():
        rc = rc or {}
        _unknown(rc, _ROOM_KEYS, f"rooms.{rid}", src)
        grid = None
        if "lights" in rc:
            g = (rc["lights"] or {}).get("grid")
            if (
                not isinstance(g, (list, tuple))
                or len(g) != 2
                or any(int(v) < 1 for v in g)
            ):
                raise ValueError(
                    f"scene 읽기 실패: rooms.{rid}.lights.grid 는 1 이상 정수 2개 ({src})"
                )
            grid = (int(g[0]), int(g[1]))
        rooms[str(rid)] = RoomConfig(folder=rc.get("folder"), grid=grid)
    lights = doc.get("lights") or {}
    size = _vec(lights["size"], 3, "lights.size", src) if "size" in lights else None
    lumens = float(lights["lumens"]) if "lumens" in lights else None
    if any(r.grid for r in rooms.values()) and (size is None or lumens is None):
        raise ValueError(
            f"scene 읽기 실패: 방 조명 grid 가 있으면 lights.size·lights.lumens 필요 ({src})"
        )
    env = doc.get("environment") or {}
    captures = None
    if "captures" in doc:
        captures = tuple(_capture(c, src) for c in doc["captures"] or [])
        names = [c.name for c in captures]
        if len(names) != len(set(names)):
            raise ValueError(f"scene 읽기 실패: captures 이름 중복 {names} ({src})")
    return SceneConfig(
        space_id=space_id,
        asset_name=asset,
        rooms=rooms,
        opening_rooms={
            str(k): str(v) for k, v in (doc.get("opening_rooms") or {}).items()
        },
        exterior_walls=tuple(str(w) for w in doc.get("exterior_walls") or ()),
        light_size=size,
        light_lumens=lumens,
        sun_lux=float(env.get("sun_lux", SUN_LUX)),
        indoor_ev100=float(env.get("indoor_ev100", INDOOR_EV100)),
        captures=captures,
        bench=_bench(doc.get("bench"), src),
        opening_defaults=_opening_defaults(doc.get("opening_defaults"), src),
        level_builder=_level_builder(doc.get("level_builder"), src),
    )


def _opening_defaults(value, src: str) -> OpeningDefaults:
    if value is None:
        return OpeningDefaults()
    if not isinstance(value, dict):
        raise TypeError(f"scene 읽기 실패: opening_defaults 는 매핑 ({src})")
    _unknown(value, _OPENING_DEFAULT_KEYS, "opening_defaults", src)
    base = OpeningDefaults()
    return OpeningDefaults(
        **{
            k: check_angle(value.get(k, getattr(base, k)), f"opening_defaults.{k}")
            for k in sorted(_OPENING_DEFAULT_KEYS)
        }
    )


def _level_builder(value, src: str) -> LevelBuilderClasses:
    if value is None:
        return LevelBuilderClasses()
    if not isinstance(value, dict):
        raise TypeError(f"scene 읽기 실패: level_builder 는 매핑 ({src})")
    _unknown(value, _LEVEL_BUILDER_KEYS, "level_builder", src)
    return LevelBuilderClasses(
        **{k: str(value.get(k) or "") for k in sorted(_LEVEL_BUILDER_KEYS)}
    )


def _bench(value, src: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise TypeError(f"scene 읽기 실패: bench 는 매핑 ({src})")
    return value


def _capture(c: dict, src: str) -> Capture:
    _unknown(c, _CAPTURE_KEYS, f"captures.{c.get('name')}", src)
    kind = c.get("kind", "view")
    if kind not in ("view", "top"):
        raise ValueError(
            f"scene 읽기 실패: captures.{c.get('name')}.kind {kind!r}(view|top) ({src})"
        )
    if "name" not in c:
        raise ValueError(f"scene 읽기 실패: captures 항목에 name 없음 ({src})")
    if kind == "view" and ("eye" not in c or "at" not in c):
        raise ValueError(
            f"scene 읽기 실패: captures.{c['name']} 는 eye·at 필요 ({src})"
        )
    hide = c.get("hide") or []
    if not isinstance(hide, (list, tuple)):
        raise TypeError(
            f"scene 읽기 실패: captures.{c['name']}.hide 는 그룹 목록 ({src})"
        )
    unknown = sorted({str(g) for g in hide} - set(GROUPS))
    if unknown:
        raise ValueError(
            f"scene 읽기 실패: captures.{c['name']}.hide 에 모르는 그룹 {unknown}"
            f"(허용 {list(GROUPS)}) ({src})"
        )
    return Capture(
        name=str(c["name"]),
        kind=kind,
        eye=_vec(c["eye"], 3, f"captures.{c['name']}.eye", src) if "eye" in c else None,
        at=_vec(c["at"], 3, f"captures.{c['name']}.at", src) if "at" in c else None,
        fov=float(c.get("fov", DEFAULT_FOV)),
        ev100=float(c["ev100"])
        if "ev100" in c
        else (TOP_EV100 if kind == "top" else None),
        open=bool(c.get("open", False)),
        hide=tuple(dict.fromkeys(str(g) for g in hide)),
    )
