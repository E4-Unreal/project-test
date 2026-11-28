"""공간 레벨 스크립트 공용(에디터 Python, -ExecutePythonScript 절대 경로): 경로·이름, 모델, 결과 JSON, 에디터 종료.

- 환경 변수(lb.py 가 넘김): SPACE_DIR(공간 폴더), SPACE_BUILD_DIR(build/<id>), SPACE_RUN_NONCE,
  SPACE_REBUILD_SHARED=1(공용 재질 다시 만들기), SPACE_KEEP_EDITOR=1(끝나도 에디터 유지)
- 콘텐츠: /Game/Spaces/<AssetName>/{Meshes,Maps,LevelInstances,Blueprints}, 공용 재질 /Game/Spaces/Shared/Materials
  - LevelInstances/LI_<Asset>_Building: 고정 메시 원본(PLA 원본), LI_<Asset>_Space: PLA·문창 BP·loose 액터(메인 맵이 놓음)
  - 문·창은 BP 의 메시 컴포넌트다. 부품 라벨은 <Door|Window>_<ID>_<컴포넌트 이름>(space_parts)
- 액터 태그: Space:<공간 id>, Space.Elem:<원본 ID>, Space.Kind:<종류>, Space.Group:<토글 그룹>(있을 때)
- 도면 해석은 levelbuilder/lb_plan(블렌더와 공용) 한 곳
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
from lb_plan import parts as P  # noqa: F401 — ue_* 스크립트가 uc.P 로 씀
from lb_plan.coords import to_ue  # noqa: F401 — ue_* 스크립트가 uc.to_ue 로 씀
from lb_plan.groups import GROUPS  # noqa: F401 — ue_* 스크립트가 uc.GROUPS 로 씀
from lb_plan.model import build_model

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
        raise RuntimeError(f"환경 변수 {name} 없음: lb.py 로 실행 필요")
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
        self.building_path = f"{self.root}/LevelInstances/LI_{a}_Building"
        self.li_path = f"{self.root}/LevelInstances/LI_{a}_Space"  # 메인 맵이 놓는 LI
        self.li_label = f"LI_{a}_Space"
        self.bp_dir = f"{self.root}/Blueprints"
        self.packed_bp = f"{self.bp_dir}/BPP_{a}_Building"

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


OPENING_KINDS = {"door": "Door", "window": "Window"}


def actor_tag(actor, prefix: str) -> str | None:
    """태그 prefix 뒤 값(없으면 None)"""
    for t in actor.tags:
        if str(t).startswith(prefix):
            return str(t)[len(prefix) :]
    return None


def expected_space_actors(model) -> int:
    """공간 LI 안 공간 태그 액터 수: PLA 1 + 문·창 BP + loose"""
    return (
        1 + len(model.units) + sum(1 for p in model.placements if p.bundle == "loose")
    )


def opening_actors(space_id: str) -> dict:
    """개구부 id → 문·창 BP 액터(Space.Kind:door|window 태그)"""
    out = {}
    for a in space_actors(space_id):
        if actor_tag(a, KIND_TAG) in OPENING_KINDS:
            out[actor_tag(a, ELEM_TAG)] = a
    return out


class PartView:
    """부품 하나(loose 액터 또는 문·창 BP 의 메시 컴포넌트)를 같은 모양으로 본다"""

    def __init__(self, label: str, actor, comp) -> None:
        self.label, self.actor, self.comp = label, actor, comp

    @property
    def location(self):
        if self.comp:
            return self.comp.get_world_location()
        return self.actor.get_actor_location()

    @property
    def rotation(self):
        return (
            self.comp.get_world_rotation()
            if self.comp
            else self.actor.get_actor_rotation()
        )

    @property
    def mesh(self):
        if self.comp is None or not isinstance(self.comp, unreal.StaticMeshComponent):
            return None
        return self.comp.static_mesh

    @property
    def mobility(self):
        target = self.comp or self.actor.root_component
        return target.mobility

    def bounds(self) -> list:
        """월드 축 정렬 경계 [x0,y0,z0,x1,y1,z1](cm). 메시 경계 상자 8 꼭짓점을 월드로 옮겨 구함"""
        mesh = self.mesh
        if mesh is None:
            origin, extent = self.actor.get_actor_bounds(False)
            return [
                origin.x - extent.x,
                origin.y - extent.y,
                origin.z - extent.z,
                origin.x + extent.x,
                origin.y + extent.y,
                origin.z + extent.z,
            ]
        box = mesh.get_bounding_box()
        xf = self.comp.get_world_transform()
        pts = []
        for x in (box.min.x, box.max.x):
            for y in (box.min.y, box.max.y):
                for z in (box.min.z, box.max.z):
                    w = xf.transform_location(unreal.Vector(x, y, z))
                    pts.append((w.x, w.y, w.z))
        return [min(q[i] for q in pts) for i in range(3)] + [
            max(q[i] for q in pts) for i in range(3)
        ]


def space_parts(space_id: str) -> dict:
    """라벨 → PartView. loose 액터(라벨 그대로)와 문·창 BP 의 메시 컴포넌트(<Door|Window>_<ID>_<컴포넌트>)"""
    out = {}
    for a in space_actors(space_id):
        kind = actor_tag(a, KIND_TAG)
        if kind in OPENING_KINDS:
            prefix = f"{OPENING_KINDS[kind]}_{actor_tag(a, ELEM_TAG)}_"
            for c in a.get_components_by_class(unreal.StaticMeshComponent):
                out[prefix + c.get_name()] = PartView(prefix + c.get_name(), a, c)
        elif isinstance(a, unreal.StaticMeshActor):
            out[a.get_actor_label()] = PartView(
                a.get_actor_label(), a, a.static_mesh_component
            )
        elif isinstance(a, unreal.RectLight):
            out[a.get_actor_label()] = PartView(a.get_actor_label(), a, None)
    return out


def apply_pose(actor, opened: bool) -> bool:
    """문·창 BP 를 계약으로 연다(1)·닫는다(0), 즉시. 게임 구현과 상관없이 같은 길이다(저장하지 않음).
    적용 확인 결과(구현체가 없거나 열린 정도가 다르면 False)"""
    lib = unreal.LevelBuilderRuntimeLibrary
    want = 1.0 if opened else 0.0
    if not lib.set_actor_open_amount(actor, want, True):
        return False
    return abs(lib.get_actor_open_amount(actor) - want) < 1e-3
