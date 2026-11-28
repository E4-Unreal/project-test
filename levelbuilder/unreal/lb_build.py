"""공간 레벨 생성(에디터 Python): 공용 재질 → 조립 명세 → LevelBuilder 플러그인 → 메인 맵.

- 입력: SPACE_DIR(floorplan·scene.yaml), SPACE_BUILD_DIR/fbx/*.fbx(lb_blender.py 출력)
- /Game/Spaces/<AssetName> 를 통째로 지우고 다시 만듦(빈 맵을 먼저 열어 맵 잠금 해제). 그 밖의 콘텐츠는 건드리지 않음
- 공용 재질 /Game/Spaces/Shared/Materials: 에셋 단위로 없는 것만 만듦. SPACE_REBUILD_SHARED=1 이면 지우고 다시 만듦
- 메시 임포트·건물 PLA·문창 BP·공간 레벨은 ULevelBuilder(C++)가 만든다. 명세: SPACE_BUILD_DIR/results/level_manifest.json
- 결과: SPACE_BUILD_DIR/results/level.json
"""

import os
import sys
import time
from pathlib import Path

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lb_unreal as uc
from lb_plan import manifest as lb_manifest

P = uc.P
MASTER = uc.MASTER_MATERIAL
GLASS = "M_Space_Glass"
# 재질 칸 → (기본색, metallic, roughness, 발광색). 인스턴스 이름은 MI_Space_<칸>
MI_SPECS = {
    P.SLOT_WALL: ((0.85, 0.85, 0.83), 0.0, 0.85, None),
    P.SLOT_FLOOR: ((0.33, 0.31, 0.29), 0.0, 0.6, None),
    P.SLOT_CEILING: ((0.9, 0.9, 0.88), 0.0, 0.9, None),
    P.SLOT_DOOR: ((0.92, 0.92, 0.9), 0.0, 0.5, None),
    P.SLOT_FRAME_DARK: ((0.11, 0.12, 0.13), 0.5, 0.45, None),
    P.SLOT_FRAME_WHITE: ((0.9, 0.9, 0.9), 0.0, 0.5, None),
    P.SLOT_METAL: ((0.75, 0.75, 0.75), 1.0, 0.3, None),
    P.SLOT_LED_HOUSING: ((0.9, 0.9, 0.9), 0.0, 0.5, None),
    P.SLOT_EMISSIVE: ((1.0, 1.0, 1.0), 0.0, 0.5, (12.0, 12.0, 11.0)),
}


def mi_name(slot: str) -> str:
    return f"MI_Space_{slot}"


def reset_folder(paths: uc.SpacePaths) -> None:
    unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    eal = unreal.EditorAssetLibrary
    if eal.does_directory_exist(paths.root) and not eal.delete_directory(paths.root):
        raise RuntimeError(f"{paths.root} 삭제 실패")
    for sub in ("Meshes", "Maps", "LevelInstances", "Blueprints"):
        eal.make_directory(f"{paths.root}/{sub}")


def _create_master(at, mel):
    master = at.create_asset(
        MASTER, uc.SHARED_MAT_DIR, unreal.Material, unreal.MaterialFactoryNew()
    )
    params = [
        (
            "BaseColor",
            unreal.MaterialExpressionVectorParameter,
            unreal.MaterialProperty.MP_BASE_COLOR,
            0,
        ),
        (
            "Metallic",
            unreal.MaterialExpressionScalarParameter,
            unreal.MaterialProperty.MP_METALLIC,
            150,
        ),
        (
            "Roughness",
            unreal.MaterialExpressionScalarParameter,
            unreal.MaterialProperty.MP_ROUGHNESS,
            300,
        ),
        (
            "Emissive",
            unreal.MaterialExpressionVectorParameter,
            unreal.MaterialProperty.MP_EMISSIVE_COLOR,
            450,
        ),
    ]
    for pname, cls, prop, y in params:
        expr = mel.create_material_expression(master, cls, -400, y)
        expr.set_editor_property("parameter_name", pname)
        if cls is unreal.MaterialExpressionVectorParameter:
            black = pname == "Emissive"
            default = (
                unreal.LinearColor(0, 0, 0, 1)
                if black
                else unreal.LinearColor(0.8, 0.8, 0.8, 1)
            )
            expr.set_editor_property("default_value", default)
        mel.connect_material_property(expr, "", prop)
    ensure_usages(master, MASTER_USAGES, mel)
    mel.recompile_material(master)
    return master


# 사용 플래그: 속성 이름 → (MaterialUsage 이름, .uasset 에 실리는 속성 이름)
NANITE = "used_with_nanite"
ISM = "used_with_instanced_static_meshes"  # Packed Level Actor 의 ISM
USAGES = {
    NANITE: ("MATUSAGE_NANITE", b"bUsedWithNanite"),
    ISM: ("MATUSAGE_INSTANCED_STATIC_MESHES", b"bUsedWithInstancedStaticMeshes"),
}
MASTER_USAGES = (NANITE, ISM)
GLASS_USAGES = (ISM,)  # 유리는 Nanite 아닌 메시에만 붙는다


def asset_file(asset):
    """에셋 패키지의 .uasset 파일 경로"""
    pkg = asset.get_path_name().split(".")[0]
    rel = pkg.removeprefix("/Game/")
    return Path(unreal.Paths.project_content_dir()) / f"{rel}.uasset"


def disk_has_usage(path, usage: str) -> bool:
    """디스크 .uasset 에 사용 플래그가 저장됐는지(태그 속성은 기본값 false 면 이름 자체가 안 실림)"""
    return Path(path).is_file() and USAGES[usage][1] in Path(path).read_bytes()


def ensure_usage(material, usage: str, mel) -> str | None:
    """재질에 사용 플래그 켜기(빠지면 새 에디터 프로세스마다 경고·자동 수정). 켠 경우 쓴 API 이름"""
    if material.get_editor_property(usage):
        return None
    enum = getattr(unreal.MaterialUsage, USAGES[usage][0], None)
    if hasattr(mel, "set_material_usage") and enum is not None:
        mel.set_material_usage(material, enum)
        api = "MaterialEditingLibrary.set_material_usage"
    else:
        material.set_editor_property(usage, True)
        api = f"set_editor_property({usage})"
    mel.recompile_material(material)
    if not material.get_editor_property(usage):
        raise RuntimeError(
            f"{material.get_name()} {usage} 사용 플래그 켜기 실패({api})"
        )
    return api


def ensure_usages(material, usages, mel) -> list:
    """여러 사용 플래그를 켠다. 켠 플래그 이름 목록"""
    return [u for u in usages if ensure_usage(material, u, mel)]


def _create_glass(at, mel):
    glass = at.create_asset(
        GLASS, uc.SHARED_MAT_DIR, unreal.Material, unreal.MaterialFactoryNew()
    )
    glass.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    glass.set_editor_property("two_sided", True)
    glass.set_editor_property(
        "translucency_lighting_mode",
        unreal.TranslucencyLightingMode.TLM_SURFACE_PER_PIXEL_LIGHTING,
    )
    for value, prop, y in (
        ((0.75, 0.85, 0.85), unreal.MaterialProperty.MP_BASE_COLOR, 0),
        (0.05, unreal.MaterialProperty.MP_ROUGHNESS, 150),
        (0.2, unreal.MaterialProperty.MP_OPACITY, 300),
    ):
        if isinstance(value, tuple):
            expr = mel.create_material_expression(
                glass, unreal.MaterialExpressionConstant3Vector, -400, y
            )
            expr.set_editor_property("constant", unreal.LinearColor(*value, 1.0))
        else:
            expr = mel.create_material_expression(
                glass, unreal.MaterialExpressionConstant, -400, y
            )
            expr.set_editor_property("r", value)
        mel.connect_material_property(expr, "", prop)
    ensure_usages(glass, GLASS_USAGES, mel)
    mel.recompile_material(glass)
    return glass


def ensure_shared_materials(rebuild: bool) -> tuple[dict, dict]:
    """칸 → 재질. 에셋마다 있으면 그대로, 없으면 만듦(rebuild 면 폴더째 다시).

    - 예외: 이미 있는 마스터·유리에 필수 사용 플래그(마스터 Nanite·ISM, 유리 ISM)가 빠졌으면 플래그만 켜고 저장(upgraded)
    - ISM 플래그는 Packed Level Actor(인스턴스 메시)에 필요하다
    """
    eal = unreal.EditorAssetLibrary
    at = unreal.AssetToolsHelpers.get_asset_tools()
    mel = unreal.MaterialEditingLibrary
    exists = eal.does_directory_exist(uc.SHARED_MAT_DIR)
    if rebuild and exists and not eal.delete_directory(uc.SHARED_MAT_DIR):
        raise RuntimeError(f"{uc.SHARED_MAT_DIR} 삭제 실패")
    eal.make_directory(uc.SHARED_MAT_DIR)
    created, kept, upgraded = [], [], []

    def get(name: str, make):
        path = f"{uc.SHARED_MAT_DIR}/{name}"
        if eal.does_asset_exist(path):
            kept.append(name)
            return eal.load_asset(path), False
        created.append(name)
        return make(), True

    def upgrade(material, name: str, usages, new: bool) -> list:
        turned = ensure_usages(material, usages, mel)
        path = asset_file(material)
        if not new and not all(disk_has_usage(path, u) for u in usages):
            # 에디터가 시작 맵을 읽을 때 메모리에서만 플래그를 켜 두므로 메모리 값이 아니라 디스크로 판단
            material.modify()
            if not eal.save_loaded_asset(material, only_if_is_dirty=False):
                raise RuntimeError(f"{name} 저장 실패")
            upgraded.append(name)
        return turned

    master, new_master = get(MASTER, lambda: _create_master(at, mel))
    usage_api = upgrade(master, MASTER, MASTER_USAGES, new_master)
    out = {}
    for slot, (color, metallic, rough, emissive) in MI_SPECS.items():
        name = mi_name(slot)

        def make_mi(
            name=name, color=color, metallic=metallic, rough=rough, emissive=emissive
        ):
            mi = at.create_asset(
                name,
                uc.SHARED_MAT_DIR,
                unreal.MaterialInstanceConstant,
                unreal.MaterialInstanceConstantFactoryNew(),
            )
            mel.set_material_instance_parent(mi, master)
            mel.set_material_instance_vector_parameter_value(
                mi, "BaseColor", unreal.LinearColor(*color, 1.0)
            )
            mel.set_material_instance_scalar_parameter_value(mi, "Metallic", metallic)
            mel.set_material_instance_scalar_parameter_value(mi, "Roughness", rough)
            if emissive:
                mel.set_material_instance_vector_parameter_value(
                    mi, "Emissive", unreal.LinearColor(*emissive, 1.0)
                )
            mel.update_material_instance(mi)
            return mi

        mi, new_mi = get(name, make_mi)
        if new_master and not new_mi:
            mel.set_material_instance_parent(
                mi, master
            )  # 마스터만 새로 만든 경우 부모 다시 연결
        out[slot] = mi
    glass, new_glass = get(GLASS, lambda: _create_glass(at, mel))
    upgrade(glass, GLASS, GLASS_USAGES, new_glass)
    out[P.SLOT_GLASS] = glass
    if (created or upgraded) and not eal.save_directory(
        uc.SHARED_MAT_DIR, only_if_is_dirty=True
    ):
        raise RuntimeError(f"{uc.SHARED_MAT_DIR} 저장 실패")
    on_disk = {
        name: {u: disk_has_usage(asset_file(mat), u) for u in usages}
        for name, mat, usages in (
            (MASTER, master, MASTER_USAGES),
            (GLASS, glass, GLASS_USAGES),
        )
    }
    missing = [
        f"{n}.{u}" for n, flags in on_disk.items() for u, ok in flags.items() if not ok
    ]
    if missing:
        raise RuntimeError(f"디스크에 사용 플래그 없음 {missing}: 저장 확인 실패")
    return out, {
        "created": created,
        "kept": kept,
        "upgraded": upgraded,
        "rebuild": rebuild,
        "usage_flags_on_disk": on_disk,
        "master_flags_turned_on": usage_api,
    }


def spawn(cls, label: str, loc, rot, folder: str):
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    actor = eas.spawn_actor_from_class(cls, loc, rot)
    if actor is None:
        raise RuntimeError(f"액터 생성 실패: {label}")
    actor.set_actor_label(label)
    actor.set_folder_path(folder)
    return actor


def run_level_builder(model, paths: uc.SpacePaths, materials: dict) -> dict:
    """조립 명세를 쓰고(재질 경로 채움) ULevelBuilder 로 메시·PLA·문창 BP·공간 레벨을 만든다"""
    if not hasattr(unreal, "LevelBuilder"):
        raise RuntimeError(
            "unreal.LevelBuilder 없음: LevelBuilder 플러그인 빌드·활성화 필요(Test.uproject Plugins, 에디터 타깃 빌드)"
        )
    man = lb_manifest.build_manifest(model, uc.fbx_dir())
    slots = {slot: mat.get_path_name() for slot, mat in materials.items()}
    for mesh in man["Meshes"]:
        mesh["Materials"] = dict(slots)
    path = lb_manifest.write_manifest(man, uc.result_path("level_manifest"))
    builder = unreal.new_object(unreal.LevelBuilder)
    if not builder.load_manifest(str(path)):
        raise RuntimeError(
            f"조립 명세 읽기 실패: {list(builder.get_result().messages)}"
        )
    r = builder.build()
    out = {
        "manifest": str(path),
        "success": bool(r.success),
        "counts": {str(k): int(v) for k, v in r.counts.items()},
        "messages": [str(m) for m in r.messages],
        "space_level": str(builder.get_space_level_path()),
        "packed_blueprint": str(builder.get_packed_blueprint_path()),
    }
    if not r.success:
        raise RuntimeError(f"LevelBuilder 빌드 실패: {out['messages']}")
    return out


def build_main_map(model, paths: uc.SpacePaths, result: dict) -> None:
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.new_level(paths.map_path):
        raise RuntimeError(f"맵 생성 실패: {paths.map_path}")
    world = unreal.EditorAssetLibrary.load_asset(paths.li_path)
    if not isinstance(world, unreal.World):
        raise TypeError(f"LI 레벨 읽기 실패: {paths.li_path}")
    rot = unreal.Rotator
    li = spawn(
        unreal.LevelInstance,
        paths.li_label,
        unreal.Vector(0, 0, 0),
        rot(0, 0, 0),
        "Building",
    )
    if not li.set_world_asset(world):
        raise RuntimeError("LevelInstance world_asset 지정 실패")
    li.load_level_instance()

    cfg = model.config
    sun_rot = rot(roll=0, pitch=-40, yaw=-60)
    sun = spawn(
        unreal.DirectionalLight,
        "Sun",
        unreal.Vector(0, 0, 1000),
        sun_rot,
        "Environment",
    )
    sun.light_component.set_mobility(unreal.ComponentMobility.MOVABLE)
    sun.light_component.set_editor_property("atmosphere_sun_light", True)
    sun.light_component.set_editor_property("intensity", cfg.sun_lux)
    sky = spawn(
        unreal.SkyLight,
        "SkyLight",
        unreal.Vector(0, 0, 1200),
        rot(0, 0, 0),
        "Environment",
    )
    sky.light_component.set_mobility(unreal.ComponentMobility.MOVABLE)
    sky.light_component.set_editor_property("real_time_capture", True)
    spawn(
        unreal.SkyAtmosphere,
        "SkyAtmosphere",
        unreal.Vector(0, 0, 0),
        rot(0, 0, 0),
        "Environment",
    )
    spawn(
        unreal.ExponentialHeightFog,
        "HeightFog",
        unreal.Vector(0, 0, -100),
        rot(0, 0, 0),
        "Environment",
    )
    ppv = spawn(
        unreal.PostProcessVolume,
        "PostProcess",
        unreal.Vector(0, 0, 0),
        rot(0, 0, 0),
        "Environment",
    )
    ppv.set_editor_property("unbound", True)
    s = ppv.settings
    s.set_editor_property("override_auto_exposure_min_brightness", True)
    s.set_editor_property("override_auto_exposure_max_brightness", True)
    s.set_editor_property("auto_exposure_min_brightness", cfg.indoor_ev100)
    s.set_editor_property("auto_exposure_max_brightness", cfg.indoor_ev100)
    ppv.set_editor_property("settings", s)
    # 가장 넓은 방 가운데, 북쪽을 봄
    r = max(model.rooms.values(), key=lambda r: (r.x1 - r.x0) * (r.y1 - r.y0))
    start = unreal.Vector(*uc.to_ue(r.center[0], r.center[1], 1.0))
    spawn(
        unreal.PlayerStart,
        "PlayerStart",
        start,
        rot(roll=0, pitch=0, yaw=-90),
        "Gameplay",
    )
    if not les.save_current_level():
        raise RuntimeError(f"맵 저장 실패: {paths.map_path}")
    result["main_map"] = {
        "li_world": li.get_world_asset().get_path_name()
    }  # 로드 확인은 check(틱 필요)


def build(result: dict) -> None:
    t0 = time.perf_counter()
    model = uc.load_model()
    paths = uc.SpacePaths(model)
    reset_folder(paths)
    materials, result["shared_materials"] = ensure_shared_materials(
        os.environ.get("SPACE_REBUILD_SHARED") == "1"
    )
    result["level_builder"] = run_level_builder(model, paths, materials)
    build_main_map(model, paths, result)
    if not unreal.EditorAssetLibrary.save_directory(paths.root, only_if_is_dirty=False):
        raise RuntimeError(f"{paths.root} 저장 실패")
    result["placements"] = len(model.placements)
    result["bundles"] = {
        b: sum(1 for p in model.placements if p.bundle == b)
        for b in ("packed", "unit", "loose")
    }
    result["assets"] = sorted(
        str(p)
        for p in unreal.EditorAssetLibrary.list_assets(paths.root, recursive=True)
    )
    result["ok"] = result["main_map"]["li_world"].startswith(paths.li_path)
    result["seconds"] = round(time.perf_counter() - t0, 1)


uc.run_and_quit("level", build)
