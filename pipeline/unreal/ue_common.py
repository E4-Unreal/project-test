"""공간 레벨 스크립트 공용(에디터 Python, -ExecutePythonScript 절대 경로): 경로, 모델 읽기, 결과 JSON, 에디터 종료.

- 환경 변수(run_space.py 가 넘김): SPACE_DIR(공간 폴더), SPACE_BUILD_DIR(build/<id>), SPACE_RUN_NONCE,
  SPACE_KEEP_EDITOR=1(끝나도 에디터 유지)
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

from spacekit import parts as P  # noqa: F401 — ue_* 스크립트가 dc.P 로 씀
from spacekit.model import build_model

ROOT_DIR = "/Game/DTSpace"
MESH_DIR = f"{ROOT_DIR}/Meshes"
MAT_DIR = f"{ROOT_DIR}/Materials"
MAP_PATH = f"{ROOT_DIR}/Maps/L_DTSpace"
LI_PATH = f"{ROOT_DIR}/LevelInstances/LI_DTSpace_Building"
BP_DIR = f"{ROOT_DIR}/Blueprints"
PLA_PATH = f"{BP_DIR}/BPP_DTSpace_Building"
LI_LABEL = "LI_DTSpace_Building"
ID_TAG = "DT.ID:"
KIND_TAG = "DT.Kind:"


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
    return list(
        unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()
    )


def actors_by_label() -> dict:
    out = {}
    for a in all_actors():
        out.setdefault(a.get_actor_label(), []).append(a)
    return out


def world_actors() -> list:
    """에디터 월드 전체 액터(Level Instance 로 로드된 레벨 포함, EditorActorSubsystem 은 LI 안을 빼먹음)"""
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    return list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor))


def space_actors() -> list:
    """공간 ID 태그가 붙은 액터(Level Instance 안 포함)"""
    return [a for a in world_actors() if any(str(t).startswith(ID_TAG) for t in a.tags)]


def open_level(path: str) -> None:
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.load_level(path):
        raise RuntimeError(f"맵 열기 실패: {path}")
