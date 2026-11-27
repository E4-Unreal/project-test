"""공간 레벨 생성(에디터 Python): 블렌더 FBX 임포트 → Level Instance 레벨 배치 → 메인 맵.

- 입력: SPACE_DIR(floorplan·scene.yaml), SPACE_BUILD_DIR/fbx/*.fbx(blender_build_parts.py 출력)
- /Game/Spaces/<AssetName> 를 통째로 지우고 다시 만듦(빈 맵을 먼저 열어 맵 잠금 해제). 그 밖의 콘텐츠는 건드리지 않음
- 공용 재질 /Game/Spaces/Shared/Materials: 에셋 단위로 없는 것만 만듦. SPACE_REBUILD_SHARED=1 이면 지우고 다시 만듦
- 결과: SPACE_BUILD_DIR/results/level.json
"""

import os
import sys
import time
from pathlib import Path

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ue_common as uc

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
RECT_LIGHT_RADIUS_CM = 900.0


def mi_name(slot: str) -> str:
    return f"MI_Space_{slot}"


def reset_folder(paths: uc.SpacePaths) -> None:
    unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    eal = unreal.EditorAssetLibrary
    if eal.does_directory_exist(paths.root) and not eal.delete_directory(paths.root):
        raise RuntimeError(f"{paths.root} 삭제 실패")
    for sub in ("Meshes", "Maps", "LevelInstances"):
        eal.make_directory(f"{paths.root}/{sub}")


def import_meshes(model, paths: uc.SpacePaths) -> dict:
    tasks = []
    for name in sorted(model.parts):
        fbx = uc.fbx_dir() / f"{name}.fbx"
        if not fbx.is_file():
            raise FileNotFoundError(f"FBX 없음: {fbx} (run_space.py parts 먼저 실행)")
        task = unreal.AssetImportTask()
        task.set_editor_property("filename", str(fbx))
        task.set_editor_property("destination_path", paths.mesh_dir)
        task.set_editor_property("destination_name", name)
        task.set_editor_property("automated", True)
        task.set_editor_property("replace_existing", True)
        task.set_editor_property("save", False)
        tasks.append(task)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)
    meshes = {}
    for name in model.parts:
        asset = unreal.EditorAssetLibrary.load_asset(f"{paths.mesh_dir}/{name}")
        if not isinstance(asset, unreal.StaticMesh):
            found = unreal.EditorAssetLibrary.list_assets(
                paths.mesh_dir, recursive=True
            )
            raise TypeError(
                f"메시 임포트 실패: {name} (있는 에셋 {[str(p) for p in found][:40]})"
            )
        meshes[name] = asset
    return meshes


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
    ensure_nanite_usage(master, mel)
    mel.recompile_material(master)
    return master


NANITE_FLAG_NAME = b"bUsedWithNanite"


def asset_file(asset):
    """에셋 패키지의 .uasset 파일 경로"""
    pkg = asset.get_path_name().split(".")[0]
    rel = pkg.removeprefix("/Game/")
    return Path(unreal.Paths.project_content_dir()) / f"{rel}.uasset"


def disk_has_nanite_usage(path) -> bool:
    """디스크 .uasset 에 Nanite 사용 플래그가 저장됐는지(태그 속성은 기본값 false 면 이름 자체가 안 실림)"""
    return Path(path).is_file() and NANITE_FLAG_NAME in Path(path).read_bytes()


def ensure_nanite_usage(master, mel) -> str | None:
    """마스터에 Nanite 사용 플래그 켜기(빠지면 새 에디터 프로세스마다 경고·자동 수정). 켠 경우 쓴 API 이름"""
    if master.get_editor_property("used_with_nanite"):
        return None
    usage = getattr(unreal.MaterialUsage, "MATUSAGE_NANITE", None)
    if hasattr(mel, "set_material_usage") and usage is not None:
        mel.set_material_usage(master, usage)
        api = "MaterialEditingLibrary.set_material_usage"
    else:
        master.set_editor_property("used_with_nanite", True)
        api = "set_editor_property(used_with_nanite)"
    mel.recompile_material(master)
    if not master.get_editor_property("used_with_nanite"):
        raise RuntimeError(f"{MASTER} Nanite 사용 플래그 켜기 실패({api})")
    return api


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
    mel.recompile_material(glass)
    return glass


def ensure_shared_materials(rebuild: bool) -> tuple[dict, dict]:
    """칸 → 재질. 에셋마다 있으면 그대로, 없으면 만듦(rebuild 면 폴더째 다시).

    - 예외: 이미 있는 마스터에 필수 사용 플래그(Nanite)가 빠졌으면 플래그만 켜고 저장(upgraded)
    - 유리 재질은 Nanite 아닌 메시에만 붙어 플래그 불필요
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

    master, new_master = get(MASTER, lambda: _create_master(at, mel))
    master_file = asset_file(master)
    usage_api = ensure_nanite_usage(master, mel)
    if not new_master and not disk_has_nanite_usage(master_file):
        # 에디터가 시작 맵을 읽을 때 메모리에서만 플래그를 켜 두므로 메모리 값이 아니라 디스크로 판단
        master.modify()
        if not eal.save_loaded_asset(master, only_if_is_dirty=False):
            raise RuntimeError(f"{MASTER} 저장 실패")
        upgraded.append(MASTER)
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
    out[P.SLOT_GLASS], _ = get(GLASS, lambda: _create_glass(at, mel))
    if (created or upgraded) and not eal.save_directory(
        uc.SHARED_MAT_DIR, only_if_is_dirty=True
    ):
        raise RuntimeError(f"{uc.SHARED_MAT_DIR} 저장 실패")
    if not disk_has_nanite_usage(master_file):
        raise RuntimeError(
            f"{MASTER} 디스크에 Nanite 사용 플래그 없음({master_file}): 저장 확인 실패"
        )
    return out, {
        "created": created,
        "kept": kept,
        "upgraded": upgraded,
        "rebuild": rebuild,
        "master_used_with_nanite": bool(master.get_editor_property("used_with_nanite")),
        "master_flag_on_disk": disk_has_nanite_usage(master_file),
        "master_flag_api": usage_api,
    }


def apply_nanite(sms, mesh, enabled: bool) -> str:
    """Nanite 켜기·끄기와 메시 다시 빌드. 쓴 API 이름(set_nanite_settings 가 없으면 속성 설정 경로)"""
    settings = mesh.get_editor_property("nanite_settings")
    settings.set_editor_property("enabled", enabled)
    if hasattr(sms, "set_nanite_settings"):
        sms.set_nanite_settings(mesh, settings, apply_changes=True)
        return "StaticMeshEditorSubsystem.set_nanite_settings"
    # 대안: UObject 속성 설정은 PostEditChangeProperty 를 불러 메시를 다시 빌드
    mesh.set_editor_property("nanite_settings", settings)
    return "set_editor_property"


def setup_meshes(model, meshes: dict, materials: dict) -> tuple[dict, list]:
    sms = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
    info = {}
    apis = set()
    for name, mesh in meshes.items():
        part = model.parts[name]
        apis.add(apply_nanite(sms, mesh, part.nanite))
        slots = []
        for i, sm in enumerate(mesh.static_materials):
            slot = str(sm.material_slot_name)
            if slot not in materials:
                raise RuntimeError(
                    f"{name} 재질 칸 {slot} 대응 없음(기대 {sorted(materials)})"
                )
            mesh.set_material(i, materials[slot])
            slots.append(slot)
        sms.remove_collisions(mesh)
        body = mesh.get_editor_property("body_setup")
        if body is None:
            raise RuntimeError(f"{name} BodySetup 없음")
        if part.collision == "box":
            sms.add_simple_collisions(mesh, unreal.ScriptCollisionShapeType.BOX)
            body = mesh.get_editor_property("body_setup")
            body.set_editor_property(
                "collision_trace_flag", unreal.CollisionTraceFlag.CTF_USE_DEFAULT
            )
        elif part.collision == "complex":
            # 개구부·틀 사이가 막히지 않게 렌더 메시 그대로 충돌
            body.set_editor_property(
                "collision_trace_flag",
                unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE,
            )
        mesh.modify()
        info[name] = {
            "slots": slots,
            "collision": part.collision,
            "nanite": part.nanite,
            "simple_shapes": sms.get_simple_collision_count(mesh),
        }
    return info, sorted(apis)


def delete_import_leftovers(meshes: dict, paths: uc.SpacePaths) -> list:
    """FBX 재질 칸 때문에 Interchange 가 만든 재질·텍스처 등(메시 외) 지우기"""
    keep = {m.get_path_name().split(".")[0] for m in meshes.values()}
    removed = []
    for path in unreal.EditorAssetLibrary.list_assets(paths.mesh_dir, recursive=True):
        pkg = str(path).split(".")[0]
        if pkg not in keep:
            if not unreal.EditorAssetLibrary.delete_asset(pkg):
                raise RuntimeError(f"임포트 부산물 삭제 실패: {pkg}")
            removed.append(pkg)
    return removed


def spawn(cls, label: str, loc, rot, folder: str):
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    actor = eas.spawn_actor_from_class(cls, loc, rot)
    if actor is None:
        raise RuntimeError(f"액터 생성 실패: {label}")
    actor.set_actor_label(label)
    actor.set_folder_path(folder)
    return actor


def build_li_level(model, meshes: dict, paths: uc.SpacePaths) -> dict:
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.new_level(paths.li_path):
        raise RuntimeError(f"레벨 생성 실패: {paths.li_path}")
    counts = {}
    spawned = {}
    for p in model.placements:
        loc = unreal.Vector(*p.location)
        if p.kind == "rect_light":
            rot = unreal.Rotator(roll=0.0, pitch=-90.0, yaw=0.0)
            actor = spawn(unreal.RectLight, p.label, loc, rot, p.folder)
            comp = actor.rect_light_component
            comp.set_mobility(unreal.ComponentMobility.MOVABLE)  # Lumen: 굽는 조명 없음
            comp.set_editor_property("intensity_units", unreal.LightUnits.LUMENS)
            comp.set_editor_property("intensity", p.light["lumens"])
            comp.set_editor_property("source_width", p.light["width_cm"])
            comp.set_editor_property("source_height", p.light["height_cm"])
            comp.set_editor_property("attenuation_radius", RECT_LIGHT_RADIUS_CM)
        else:
            rot = unreal.Rotator(roll=0.0, pitch=0.0, yaw=p.yaw)
            actor = spawn(unreal.StaticMeshActor, p.label, loc, rot, p.folder)
            comp = actor.static_mesh_component
            comp.set_mobility(
                unreal.ComponentMobility.MOVABLE
                if p.movable
                else unreal.ComponentMobility.STATIC
            )
            comp.set_static_mesh(meshes[p.mesh])
            if model.parts[p.mesh].collision == "none":
                comp.set_collision_profile_name("NoCollision")
                comp.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        actor.tags = paths.tags(p.ident, p.kind, p.groups)
        counts[p.kind] = counts.get(p.kind, 0) + 1
        spawned[p.label] = actor
    rule = unreal.AttachmentRule.KEEP_WORLD
    for p in model.placements:
        if p.attach_to:
            # 유리는 본체와 같은 피벗·위치라 월드 유지로 붙여도 상대 변환 0
            spawned[p.label].attach_to_actor(
                spawned[p.attach_to], "", rule, rule, rule, False
            )
    if not les.save_current_level():
        raise RuntimeError(f"레벨 저장 실패: {paths.li_path}")
    return counts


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
    meshes = import_meshes(model, paths)
    materials, result["shared_materials"] = ensure_shared_materials(
        os.environ.get("SPACE_REBUILD_SHARED") == "1"
    )
    result["mesh_setup"], result["nanite_api"] = setup_meshes(model, meshes, materials)
    result["removed_import_leftovers"] = delete_import_leftovers(meshes, paths)
    if not unreal.EditorAssetLibrary.save_directory(paths.root, only_if_is_dirty=False):
        raise RuntimeError(f"{paths.root} 저장 실패")
    result["li_actor_counts"] = build_li_level(model, meshes, paths)
    build_main_map(model, paths, result)
    if not unreal.EditorAssetLibrary.save_directory(paths.root, only_if_is_dirty=False):
        raise RuntimeError(f"{paths.root} 저장 실패")
    result["placements"] = len(model.placements)
    result["assets"] = sorted(
        str(p)
        for p in unreal.EditorAssetLibrary.list_assets(paths.root, recursive=True)
    )
    result["ok"] = result["main_map"]["li_world"].startswith(paths.li_path)
    result["seconds"] = round(time.perf_counter() - t0, 1)


uc.run_and_quit("level", build)
