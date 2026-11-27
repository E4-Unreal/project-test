"""dt-space 레벨 스크립트 공용: 경로, 도면 모델 읽기, 결과 JSON, 에디터 종료.

에디터 Python(-ExecutePythonScript) 전용. 도면 해석은 Test/SourceArt/DTSpace/dtspace_yaml.py(블렌더와 공용) 한 곳
"""

import json
import os
import sys
import traceback

import unreal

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


def project_dir() -> str:
    return os.path.abspath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))


def source_art_dir() -> str:
    return os.path.join(project_dir(), "SourceArt", "DTSpace")


def export_dir() -> str:
    return os.path.join(source_art_dir(), "Export")


def _import_yaml_module():
    # PyYAML 은 블렌더와 공유하는 .pylib(순수 Python 부분만 사용, 언리얼 3.11)
    for p in (source_art_dir(), os.path.join(source_art_dir(), ".pylib")):
        if p not in sys.path:
            sys.path.insert(0, p)
    import dtspace_yaml

    return dtspace_yaml


dy = _import_yaml_module()


def load_model():
    path = dy.default_yaml_path()
    if not path.is_file():
        raise FileNotFoundError(f"도면 없음: {path}")
    return dy.build_model(path)


def result_path(name: str) -> str:
    out_dir = os.environ.get("DTSPACE_RESULT_DIR") or os.path.join(project_dir(), "Saved", "DTSpace")
    os.makedirs(out_dir, exist_ok=True)
    return os.path.join(out_dir, f"{name}.json")


def write_result(name: str, result: dict) -> str:
    path = result_path(name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    unreal.log(f"DTSpace 결과 기록: {path} ok={result.get('ok')}")
    return path


def run_and_quit(name: str, body) -> None:
    """body(result) 실행 → 예외 포함 결과 기록 → 에디터 종료(동기 스크립트용)"""
    result = {"ok": False}
    try:
        body(result)
    except Exception:  # noqa: BLE001 — 에디터·블렌더 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
        result["ok"] = False
        result["error"] = traceback.format_exc()
    write_result(name, result)
    quit_editor()


def quit_editor() -> None:
    if os.environ.get("DTSPACE_KEEP_EDITOR") != "1":
        unreal.SystemLibrary.quit_editor()


def all_actors() -> list:
    return list(unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors())


def actors_by_label() -> dict:
    out = {}
    for a in all_actors():
        out.setdefault(a.get_actor_label(), []).append(a)
    return out


def world_actors() -> list:
    """에디터 월드 전체 액터(Level Instance 로 로드된 레벨 포함, EditorActorSubsystem 은 LI 안을 빼먹음)"""
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    return list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor))


def dt_actors() -> list:
    """DT.ID 태그가 붙은 액터(Level Instance 안 포함)"""
    return [a for a in world_actors() if any(str(t).startswith(ID_TAG) for t in a.tags)]


def open_level(path: str) -> None:
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.load_level(path):
        raise RuntimeError(f"맵 열기 실패: {path}")
