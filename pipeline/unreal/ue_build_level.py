"""dt-space 레벨 생성(에디터 Python): 블렌더 FBX 임포트 → Level Instance 레벨 배치 → 메인 맵 → Packed Level Actor 시험.

- 입력: floorplans/dt-space.yaml(배치), Test/SourceArt/DTSpace/Export/*.fbx(build_models.py 출력)
- /Game/DTSpace 를 통째로 지우고 다시 만듦(빈 맵을 먼저 열어 L_DTSpace 잠금 해제). 그 밖의 콘텐츠는 건드리지 않음
- 결과: Saved/DTSpace/build.json(또는 DTSPACE_RESULT_DIR)
실행 예: UnrealEditor.exe Test.uproject -RenderOffscreen -unattended -nosplash -nosound -ExecutePythonScript=<이 파일>
"""

import os
import sys
import time

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ue_common as dc

dy = dc.P

# 인스턴스 재질: 이름 → (기본색, metallic, roughness, 발광색)
MI_SPECS = {
    "MI_DT_Wall": ((0.85, 0.85, 0.83), 0.0, 0.85, None),
    "MI_DT_Floor": ((0.33, 0.31, 0.29), 0.0, 0.6, None),
    "MI_DT_Ceiling": ((0.9, 0.9, 0.88), 0.0, 0.9, None),
    "MI_DT_DoorPaint": ((0.92, 0.92, 0.9), 0.0, 0.5, None),
    "MI_DT_FrameDark": ((0.11, 0.12, 0.13), 0.5, 0.45, None),
    "MI_DT_FrameWhite": ((0.9, 0.9, 0.9), 0.0, 0.5, None),
    "MI_DT_Metal": ((0.75, 0.75, 0.75), 1.0, 0.3, None),
    "MI_DT_LED": ((1.0, 1.0, 1.0), 0.0, 0.5, (12.0, 12.0, 11.0)),
}
SLOT_MATERIAL = {
    dy.SLOT_WALL: "MI_DT_Wall",
    dy.SLOT_FLOOR: "MI_DT_Floor",
    dy.SLOT_CEILING: "MI_DT_Ceiling",
    dy.SLOT_DOOR: "MI_DT_DoorPaint",
    dy.SLOT_FRAME_DARK: "MI_DT_FrameDark",
    dy.SLOT_FRAME_WHITE: "MI_DT_FrameWhite",
    dy.SLOT_METAL: "MI_DT_Metal",
    dy.SLOT_LED_HOUSING: "MI_DT_FrameWhite",
    dy.SLOT_EMISSIVE: "MI_DT_LED",
    dy.SLOT_GLASS: "M_DT_Glass",
}
RECT_LIGHT_LUMENS = 3000.0  # 40 W 평판등 가정
INDOOR_EV100 = 9.5  # 실내 고정 노출(가정값)
SUN_LUX = 10000.0  # 흐린 낮 정도(가정값, 기본 10 lux 면 창밖 하늘이 검게 나옴)


def reset_folder() -> None:
    unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    eal = unreal.EditorAssetLibrary
    if eal.does_directory_exist(dc.ROOT_DIR) and not eal.delete_directory(dc.ROOT_DIR):
        raise RuntimeError(f"{dc.ROOT_DIR} 삭제 실패")
    for sub in ("Meshes", "Materials", "Maps", "LevelInstances", "Blueprints"):
        eal.make_directory(f"{dc.ROOT_DIR}/{sub}")


def import_meshes(model) -> dict:
    tasks = []
    for name in sorted(model.parts):
        fbx = str(dc.fbx_dir() / f"{name}.fbx")
        if not os.path.isfile(fbx):
            raise FileNotFoundError(f"FBX 없음: {fbx} (build_models.py 먼저 실행)")
        task = unreal.AssetImportTask()
        task.set_editor_property("filename", fbx)
        task.set_editor_property("destination_path", dc.MESH_DIR)
        task.set_editor_property("destination_name", name)
        task.set_editor_property("automated", True)
        task.set_editor_property("replace_existing", True)
        task.set_editor_property("save", False)
        tasks.append(task)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)
    meshes = {}
    for name in model.parts:
        asset = unreal.EditorAssetLibrary.load_asset(f"{dc.MESH_DIR}/{name}")
        if not isinstance(asset, unreal.StaticMesh):
            found = [
                str(p)
                for p in unreal.EditorAssetLibrary.list_assets(
                    dc.MESH_DIR, recursive=True
                )
            ]
            raise TypeError(f"메시 임포트 실패: {name} (있는 에셋 {found[:40]})")
        meshes[name] = asset
    return meshes


def create_materials() -> dict:
    at = unreal.AssetToolsHelpers.get_asset_tools()
    mel = unreal.MaterialEditingLibrary
    master = at.create_asset(
        "M_DT_Master", dc.MAT_DIR, unreal.Material, unreal.MaterialFactoryNew()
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
            default = (
                unreal.LinearColor(0, 0, 0, 1)
                if pname == "Emissive"
                else unreal.LinearColor(0.8, 0.8, 0.8, 1)
            )
            expr.set_editor_property("default_value", default)
        mel.connect_material_property(expr, "", prop)
    mel.recompile_material(master)

    out = {}
    for name, (color, metallic, rough, emissive) in MI_SPECS.items():
        mi = at.create_asset(
            name,
            dc.MAT_DIR,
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
        out[name] = mi

    glass = at.create_asset(
        "M_DT_Glass", dc.MAT_DIR, unreal.Material, unreal.MaterialFactoryNew()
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
    out["M_DT_Glass"] = glass
    return out


def setup_meshes(model, meshes: dict, materials: dict) -> dict:
    sms = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
    info = {}
    for name, mesh in meshes.items():
        part = model.parts[name]
        nanite = mesh.get_editor_property("nanite_settings")
        nanite.set_editor_property(
            "enabled", False
        )  # 반투명 유리 불가·저폴리 건축 메시
        mesh.set_editor_property("nanite_settings", nanite)
        slots = []
        for i, sm in enumerate(mesh.static_materials):
            slot = str(sm.material_slot_name)
            if slot not in SLOT_MATERIAL:
                raise RuntimeError(
                    f"{name} 재질 칸 {slot} 대응 없음(기대 {sorted(SLOT_MATERIAL)})"
                )
            mesh.set_material(i, materials[SLOT_MATERIAL[slot]])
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
            "simple_shapes": sms.get_simple_collision_count(mesh),
        }
    return info


def delete_import_leftovers(meshes: dict) -> list:
    """FBX 재질 칸 때문에 Interchange 가 만든 재질·텍스처 등(메시 외) 지우기"""
    keep = {m.get_path_name().split(".")[0] for m in meshes.values()}
    removed = []
    for path in unreal.EditorAssetLibrary.list_assets(dc.MESH_DIR, recursive=True):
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


def build_li_level(model, meshes: dict) -> dict:
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.new_level(dc.LI_PATH):
        raise RuntimeError(f"레벨 생성 실패: {dc.LI_PATH}")
    counts = {}
    for p in model.placements:
        loc = unreal.Vector(*p.location)
        if p.kind == "rect_light":
            actor = spawn(
                unreal.RectLight,
                p.label,
                loc,
                unreal.Rotator(roll=0.0, pitch=-90.0, yaw=0.0),
                p.folder,
            )
            comp = actor.rect_light_component
            comp.set_editor_property("intensity_units", unreal.LightUnits.LUMENS)
            comp.set_editor_property("intensity", RECT_LIGHT_LUMENS)
            comp.set_editor_property("source_width", p.light["width_cm"])
            comp.set_editor_property("source_height", p.light["height_cm"])
            comp.set_editor_property("attenuation_radius", 900.0)
        else:
            actor = spawn(
                unreal.StaticMeshActor,
                p.label,
                loc,
                unreal.Rotator(roll=0.0, pitch=0.0, yaw=p.yaw),
                p.folder,
            )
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
        actor.tags = [
            unreal.Name(f"{dc.ID_TAG}{p.ident}"),
            unreal.Name(f"{dc.KIND_TAG}{p.kind}"),
        ]
        counts[p.kind] = counts.get(p.kind, 0) + 1
    if not les.save_current_level():
        raise RuntimeError(f"레벨 저장 실패: {dc.LI_PATH}")
    return counts


def build_main_map(result: dict) -> None:
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.new_level(dc.MAP_PATH):
        raise RuntimeError(f"맵 생성 실패: {dc.MAP_PATH}")
    world = unreal.EditorAssetLibrary.load_asset(dc.LI_PATH)
    if not isinstance(world, unreal.World):
        raise TypeError(f"LI 레벨 읽기 실패: {dc.LI_PATH}")
    li = spawn(
        unreal.LevelInstance,
        dc.LI_LABEL,
        unreal.Vector(0, 0, 0),
        unreal.Rotator(0, 0, 0),
        "Building",
    )
    if not li.set_world_asset(world):
        raise RuntimeError("LevelInstance world_asset 지정 실패")
    li.load_level_instance()

    rot = unreal.Rotator
    sun = spawn(
        unreal.DirectionalLight,
        "Sun",
        unreal.Vector(0, 0, 1000),
        rot(roll=0, pitch=-40, yaw=-60),
        "Environment",
    )
    sun.light_component.set_editor_property("atmosphere_sun_light", True)
    sun.light_component.set_editor_property("intensity", SUN_LUX)
    sky = spawn(
        unreal.SkyLight,
        "SkyLight",
        unreal.Vector(0, 0, 1200),
        rot(0, 0, 0),
        "Environment",
    )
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
    s.set_editor_property("auto_exposure_min_brightness", INDOOR_EV100)
    s.set_editor_property("auto_exposure_max_brightness", INDOOR_EV100)
    ppv.set_editor_property("settings", s)
    r = dc.load_model().rooms["R02"]
    start = unreal.Vector(
        (r.x0 + r.x1) / 2 * 100, -((r.y0 + r.y1) / 2 - 1.5) * 100, 100
    )  # 남쪽 창 쪽에서 북쪽을 봄
    spawn(
        unreal.PlayerStart,
        "PlayerStart",
        start,
        rot(roll=0, pitch=0, yaw=-90),
        "Gameplay",
    )
    if not les.save_current_level():
        raise RuntimeError(f"맵 저장 실패: {dc.MAP_PATH}")
    result["main_map"] = {
        "li_world": li.get_world_asset().get_path_name()
    }  # 로드 확인은 check(틱 필요)


def _ism_count(actor) -> int:
    return len(actor.get_components_by_class(unreal.InstancedStaticMeshComponent))


def try_packed_level_actor(result: dict) -> None:
    """LI 로부터 Packed Level Actor 블루프린트 시험(에디터 Python 에 노출된 함수만)"""
    world = unreal.EditorAssetLibrary.load_asset(dc.LI_PATH)
    info = {}
    bp = unreal.BlueprintEditorLibrary.create_blueprint_asset_with_parent(
        dc.PLA_PATH, unreal.PackedLevelActor
    )
    info["blueprint_created"] = bp is not None
    if bp is not None:
        cdo = unreal.get_default_object(
            unreal.BlueprintEditorLibrary.generated_class(bp)
        )
        info["cdo_set_world_asset"] = bool(cdo.set_world_asset(world))
        unreal.BlueprintEditorLibrary.compile_blueprint(bp)
        unreal.EditorAssetLibrary.save_loaded_asset(bp, False)
    # 저장하지 않는 빈 맵에서 인스턴스의 ISM(묶인 메시) 수 확인
    unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    if bp is not None:
        inst = eas.spawn_actor_from_class(
            unreal.BlueprintEditorLibrary.generated_class(bp), unreal.Vector(0, 0, 0)
        )
        info["blueprint_instance_ism"] = _ism_count(inst) if inst else None
    plain = eas.spawn_actor_from_class(unreal.PackedLevelActor, unreal.Vector(0, 0, 0))
    plain.set_world_asset(world)
    plain.load_level_instance()
    info["plain_actor_ism"] = _ism_count(plain)
    info["packed"] = bool(info.get("blueprint_instance_ism"))
    if bp is not None and not info["packed"]:
        # 묶이지 않은 빈 블루프린트는 PLA 로 오해되므로 지움(묶기 함수 FPackedLevelActorUtils 는 Python 미노출)
        if not unreal.EditorAssetLibrary.delete_asset(dc.PLA_PATH):
            raise RuntimeError(f"빈 PLA 블루프린트 삭제 실패: {dc.PLA_PATH}")
        info["blueprint_deleted"] = True
    result["packed_level_actor"] = info


def build(result: dict) -> None:
    t0 = time.perf_counter()
    model = dc.load_model()
    reset_folder()
    meshes = import_meshes(model)
    materials = create_materials()
    result["mesh_setup"] = setup_meshes(model, meshes, materials)
    result["removed_import_leftovers"] = delete_import_leftovers(meshes)
    if not unreal.EditorAssetLibrary.save_directory(
        dc.ROOT_DIR, only_if_is_dirty=False
    ):
        raise RuntimeError(f"{dc.ROOT_DIR} 저장 실패")
    result["li_actor_counts"] = build_li_level(model, meshes)
    build_main_map(result)
    try_packed_level_actor(result)
    if not unreal.EditorAssetLibrary.save_directory(
        dc.ROOT_DIR, only_if_is_dirty=False
    ):
        raise RuntimeError(f"{dc.ROOT_DIR} 저장 실패")
    result["placements"] = len(model.placements)
    result["assets"] = sorted(
        str(p)
        for p in unreal.EditorAssetLibrary.list_assets(dc.ROOT_DIR, recursive=True)
    )
    result["ok"] = result["main_map"]["li_world"].startswith(dc.LI_PATH)
    result["seconds"] = round(time.perf_counter() - t0, 1)


dc.run_and_quit("level", build)
