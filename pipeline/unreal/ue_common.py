"""공간 레벨 스크립트 공용(에디터 Python, -ExecutePythonScript 절대 경로): 경로·이름, 모델, 결과 JSON, 에디터 종료.

- 환경 변수(run_space.py 가 넘김): SPACE_DIR(공간 폴더), SPACE_BUILD_DIR(build/<id>), SPACE_RUN_NONCE,
  SPACE_REBUILD_SHARED=1(공용 재질 다시 만들기), SPACE_KEEP_EDITOR=1(끝나도 에디터 유지)
- 콘텐츠: /Game/Spaces/<AssetName>/{Meshes,Maps,LevelInstances}, 공용 재질 /Game/Spaces/Shared/Materials
- 액터 태그: Space:<공간 id>, Space.Elem:<원본 ID>, Space.Kind:<종류>, Space.Group:<토글 그룹>(있을 때)
- 도면 해석은 pipeline/spacekit(블렌더와 공용) 한 곳
"""

import json
import os
import sys
import traceback
from pathlib import Path

import unreal

PIPELINE_DIR = Path(__file__).resolve().parents[1]
for _p in (PIPELINE_DIR, PIPELINE_DIR / ".pylib"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import yaml
from spacekit import parts as P  # noqa: F401 — ue_* 스크립트가 uc.P 로 씀
from spacekit.coords import to_ue  # noqa: F401 — ue_* 스크립트가 uc.to_ue 로 씀
from spacekit.groups import GROUPS  # noqa: F401 — ue_* 스크립트가 uc.GROUPS 로 씀
from spacekit.model import build_model

SPACES_ROOT = "/Game/Spaces"
SHARED_MAT_DIR = f"{SPACES_ROOT}/Shared/Materials"
MASTER_MATERIAL = "M_Space_Master"
SPACE_TAG = "Space:"
ELEM_TAG = "Space.Elem:"
KIND_TAG = "Space.Kind:"
GROUP_TAG = "Space.Group:"


def _env_dir(name: str) -> Path:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"환경 변수 {name} 없음: run_space.py 로 실행 필요")
    return Path(value)


def space_dir() -> Path:
    return _env_dir("SPACE_DIR")


def build_dir() -> Path:
    return _env_dir("SPACE_BUILD_DIR")


def fbx_dir() -> Path:
    return build_dir() / "fbx"


def load_model():
    return build_model(space_dir())


def load_expect() -> dict:
    path = space_dir() / "expect.yaml"
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


class SpacePaths:
    """공간 하나의 언리얼 콘텐츠 경로·라벨"""

    def __init__(self, model) -> None:
        a = model.config.asset_name
        self.space_id = model.config.space_id
        self.root = f"{SPACES_ROOT}/{a}"
        self.mesh_dir = f"{self.root}/Meshes"
        self.map_path = f"{self.root}/Maps/L_{a}"
        self.li_path = f"{self.root}/LevelInstances/LI_{a}_Building"
        self.li_label = f"LI_{a}_Building"

    def tags(self, ident: str, kind: str, groups=()) -> list:
        return [
            unreal.Name(f"{SPACE_TAG}{self.space_id}"),
            unreal.Name(f"{ELEM_TAG}{ident}"),
            unreal.Name(f"{KIND_TAG}{kind}"),
            *(unreal.Name(f"{GROUP_TAG}{g}") for g in groups),
        ]


def actor_groups(actor) -> list:
    """액터 태그의 토글 그룹 이름(정렬)"""
    return sorted(
        str(t)[len(GROUP_TAG) :] for t in actor.tags if str(t).startswith(GROUP_TAG)
    )


def result_path(name: str) -> Path:
    out = build_dir() / "results"
    out.mkdir(parents=True, exist_ok=True)
    return out / f"{name}.json"


def write_result(name: str, result: dict) -> Path:
    result["nonce"] = os.environ.get("SPACE_RUN_NONCE", "")
    path = result_path(name)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    unreal.log(f"공간 결과 기록: {path} ok={result.get('ok')}")
    return path


def run_and_quit(name: str, body) -> None:
    """body(result) 실행 → 예외 포함 결과 기록 → 에디터 종료(동기 스크립트용)"""
    result = {"ok": False}
    try:
        body(result)
    except Exception:  # noqa: BLE001 — 에디터 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
        result["ok"] = False
        result["error"] = traceback.format_exc()
    try:
        write_result(name, result)
    finally:
        quit_editor()


def quit_editor() -> None:
    if os.environ.get("SPACE_KEEP_EDITOR") != "1":
        unreal.SystemLibrary.quit_editor()


def all_actors() -> list:
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    return list(eas.get_all_level_actors())


def actors_by_label() -> dict:
    out = {}
    for a in all_actors():
        out.setdefault(a.get_actor_label(), []).append(a)
    return out


def world_actors() -> list:
    """에디터 월드 전체 액터(Level Instance 로 로드된 레벨 포함, EditorActorSubsystem 은 LI 안을 빼먹음)"""
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    return list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor))


def space_actors(space_id: str) -> list:
    """그 공간 태그가 붙은 액터(Level Instance 안 포함)"""
    want = f"{SPACE_TAG}{space_id}"
    return [a for a in world_actors() if any(str(t) == want for t in a.tags)]


def toggle_components(actor) -> list:
    """토글 대상 컴포넌트: 액터 자신의 메시·조명(에디터 전용 아이콘 Billboard 등 제외)"""
    out = []
    for cls in (unreal.MeshComponent, unreal.LightComponentBase):
        out += [c for c in actor.get_components_by_class(cls) if c.get_owner() == actor]
    return out


def group_actors(space_id: str | None, group: str) -> list:
    """토글 그룹 태그가 붙은 액터(Level Instance 안 포함). space_id 가 None 이면 열린 월드의 모든 공간"""
    want = f"{GROUP_TAG}{group}"
    space = None if space_id is None else f"{SPACE_TAG}{space_id}"
    out = []
    for a in world_actors():
        tags = {str(t) for t in a.tags}
        if want in tags and (space is None or space in tags):
            out.append(a)
    return out


def set_group_visible(
    space_id: str | None, group: str, visible: bool, components: bool = True
) -> int:
    """토글 그룹 켜기·끄기(저장하지 않음). 바뀐 액터 수.

    - 에디터 임시 숨김(저장 안 되는 에디터 전용 상태)은 늘 바꿈
    - components=True 면 액터 자신의 씬 컴포넌트 visibility 도(촬영·조명 끄기). 붙은 유리 액터는 자기 태그로 따로 처리
    - 레벨 파일에 남는 컴포넌트 visibility 는 저장 전 되돌려야 하므로 에디터 도구는 components=False
    """
    changed = 0
    for a in group_actors(space_id, group):
        diff = a.is_temporarily_hidden_in_editor() == visible
        a.set_is_temporarily_hidden_in_editor(not visible)
        if components:
            for comp in toggle_components(a):
                if comp.is_visible() != visible:
                    diff = True
                    comp.set_visibility(visible, False)
        changed += int(diff)
    return changed


def has_space_tag(actor) -> bool:
    return any(str(t).startswith(SPACE_TAG) for t in actor.tags)


def open_level(path: str) -> None:
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.load_level(path):
        raise RuntimeError(f"맵 열기 실패: {path}")


def apply_pose(actor, pose, sign: float = 1.0) -> bool:
    """열린 자세 증분 적용(sign=-1 이면 되돌림, 저장하지 않음). 적용 확인 결과"""
    rot = actor.get_actor_rotation()
    want = unreal.Rotator(
        roll=rot.roll + sign * pose.roll,
        pitch=rot.pitch,
        yaw=rot.yaw + sign * pose.yaw,
    )
    actor.set_actor_rotation(want, False)
    if any(pose.offset):
        loc = actor.get_actor_location()
        dx, dy, dz = (sign * v for v in pose.offset)
        actor.set_actor_location(
            unreal.Vector(loc.x + dx, loc.y + dy, loc.z + dz), False, False
        )
    got = actor.get_actor_rotation()
    yaw_ok = abs(((got.yaw - want.yaw) + 180) % 360 - 180) < 0.1
    return yaw_ok and abs(got.roll - want.roll) < 0.1
