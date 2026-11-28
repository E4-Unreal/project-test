"""방별 성능·화질 테스트 준비(에디터 Python): 벤치 계획 JSON(SPACE_BENCH_PLAN, lb_bench 이 만듦)대로 에셋만 만듦.

- 방마다 카메라 시퀀스(계획의 sequence 경로·키): 예열 정지 → 정면 정지 → 좌우 회전 → 멈춤 → 올려다보기
  → 올려다본 채 회전 → 멈춤(플러그인 Sequence 테스트가 재생·CSV 기록)
- 벤치 맵(계획의 map): 메인 맵 복제. PlayerStart 를 슬래브 아래로 옮겨 기본 폰(구)이 화면에 안 나오게 하고,
  계획의 카메라마다 고정 카메라(AutomatedPerfTestStaticCamera, 라벨 = 계획 label)를 둠. 메인 맵은 바꾸지 않음
- 개구부·사례마다 여닫이 시퀀스(계획의 openings[ID].cases): 카메라 두 대(open 면 → back 면 컷), 구동 액터
  (LevelBuilderOpeningDriver, Spawnable, 템플릿 target_tag·target_part(All 이면 비움))의 OpenAmount float 키(LINEAR),
  구간 마커. 만들기 전에 벤치 폴더의 옛 LS_*_Bench_Open_* 를 지움(옛 이름 고아 방지)
- 시퀀스마다 구간 마커(회전: 구간 이름, 여닫이: warmup·<면>.<구간>)를 단다. 실행기가 마커로 구간을 나눈다
- 시점·좌표·여유 검사는 계획이 이미 함(UE cm·도). 여기서는 배치 계산을 하지 않음
- 레벨 단계가 공간 폴더를 지우므로 bench 때마다 다시 만들고 저장소에는 넣지 않음(.gitignore)
- 결과: SPACE_BUILD_DIR/results/bench.json(맵, 방별 시퀀스, 카메라 라벨)
"""

import json
import os
import sys

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lb_unreal as uc


def load_plan() -> dict:
    path = os.environ.get("SPACE_BENCH_PLAN")
    if not path or not os.path.isfile(path):
        raise RuntimeError(
            f"벤치 계획 읽기 실패: SPACE_BENCH_PLAN={path!r} 없음(lb bench 로 실행)"
        )
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _binding_id(seq, binding):
    for fn in ("get_portable_binding_id", "get_binding_id"):
        f = getattr(seq, fn, None)
        if f is not None:
            try:
                return f(binding)
            except TypeError:
                continue
    return unreal.MovieSceneSequenceExtensions.get_binding_id(seq, binding)


def _replace(path: str) -> None:
    eal = unreal.EditorAssetLibrary
    if eal.does_asset_exist(path) and not eal.delete_asset(path):
        raise RuntimeError(f"기존 벤치 에셋 삭제 실패: {path}")


LINEAR = unreal.MovieSceneKeyInterpolation.LINEAR


def _add_markers(seq, markers, fps: int) -> int:
    """구간 마커 [[이름, s]] → 시퀀스 표시 프레임"""
    for name, t in markers:
        mark = unreal.MovieSceneMarkedFrame()
        mark.set_editor_property("frame_number", unreal.FrameNumber(round(t * fps)))
        mark.set_editor_property("label", name)
        unreal.MovieSceneSequenceExtensions.add_marked_frame(seq, mark)
    return len(markers)


def _new_sequence(path: str, fps: int, total: int):
    folder, name = path.rsplit("/", 1)
    _replace(path)
    tools = unreal.AssetToolsHelpers.get_asset_tools()
    seq = tools.create_asset(
        name, folder, unreal.LevelSequence, unreal.LevelSequenceFactoryNew()
    )
    if seq is None:
        raise RuntimeError(f"벤치 시퀀스 생성 실패: {path}")
    seq.set_display_rate(unreal.FrameRate(fps, 1))
    seq.set_tick_resolution(unreal.FrameRate(fps, 1))
    seq.set_playback_start(0)
    seq.set_playback_end(total)
    return seq


def _fixed_camera(seq, total: int, eye, pitch: float, yaw: float, fov: float):
    """고정 카메라 Spawnable(변환 키 하나)"""
    binding = seq.add_spawnable_from_class(unreal.CameraActor)
    template = binding.get_object_template()
    if template is not None:
        template.camera_component.set_editor_property("field_of_view", fov)
    section = binding.add_track(unreal.MovieScene3DTransformTrack).add_section()
    section.set_range(0, total)
    ch = section.get_all_channels()
    t = unreal.FrameNumber(0)
    for i, v in enumerate((*eye, 0.0, pitch, yaw, 1.0, 1.0, 1.0)):
        ch[i].add_key(t, float(v), interpolation=LINEAR)
    return binding


def _remove_opening_sequences(folder: str) -> list[str]:
    """벤치 폴더의 여닫이 시퀀스(LS_*_Bench_Open_*) 삭제. 지운 경로 목록"""
    eal = unreal.EditorAssetLibrary
    if not eal.does_directory_exist(folder):
        return []
    removed = []
    for path in eal.list_assets(folder, recursive=False, include_folder=False):
        name = path.rsplit("/", 1)[-1].split(".", 1)[0]
        if name.startswith("LS_") and "_Bench_Open_" in name:
            if not eal.delete_asset(path.split(".", 1)[0]):
                raise RuntimeError(f"옛 여닫이 시퀀스 삭제 실패: {path}")
            removed.append(path.split(".", 1)[0])
    return removed


def _make_opening_sequence(plan: dict, op: dict, case: dict) -> dict:
    """여닫이 시퀀스(사례 하나): open 면 → back 면 카메라 컷, 구동 액터 OpenAmount 키, 마커"""
    fps = plan["fps"]
    total = round(op["total_s"] * fps)
    path = case["sequence"]
    seq = _new_sequence(path, fps, total)
    cut_track = seq.add_track(unreal.MovieSceneCameraCutTrack)
    for face in ("open", "back"):
        f = op["faces"][face]
        cam = _fixed_camera(seq, total, f["eye_ue"], f["pitch"], f["yaw"], f["fov"])
        a, b = (round(t * fps) for t in op["cut_s"][face])
        cut = cut_track.add_section()
        cut.set_range(a, b)
        cut.set_camera_binding_id(_binding_id(seq, cam))
    driver_cls = getattr(unreal, "LevelBuilderOpeningDriver", None)
    if driver_cls is None:
        raise RuntimeError(
            "LevelBuilderOpeningDriver 클래스 없음: LevelBuilder 플러그인(TestTools 모듈) 빌드 필요"
        )
    driver = seq.add_spawnable_from_class(driver_cls)
    template = driver.get_object_template()
    if template is None:
        raise RuntimeError(f"구동 액터 템플릿 없음: {path}")
    template.set_editor_property("target_tag", op["target_tag"])
    template.set_editor_property("target_part", case["target_part"])
    track = driver.add_track(unreal.MovieSceneFloatTrack)
    track.set_property_name_and_path("OpenAmount", "OpenAmount")
    section = track.add_section()
    section.set_range(0, total)
    channel = section.get_all_channels()[0]
    for t, v in op["keys"]:
        channel.add_key(
            unreal.FrameNumber(round(t * fps)), float(v), interpolation=LINEAR
        )
    got_keys = len(channel.get_keys())
    if got_keys != len(op["keys"]):
        raise RuntimeError(f"구동 액터 키 {got_keys} ≠ {len(op['keys'])}: {path}")
    markers = _add_markers(seq, op["markers"], fps)
    if not unreal.EditorAssetLibrary.save_asset(path, only_if_is_dirty=False):
        raise RuntimeError(f"벤치 시퀀스 저장 실패: {path}")
    return {
        "sequence": path,
        "target_part": case["target_part"],
        "keys": got_keys,
        "markers": markers,
        "frames": total,
    }


def _make_sequence(path: str, plan: dict, room: dict):
    folder, name = path.rsplit("/", 1)
    total, fps = plan["total_frames"], plan["fps"]
    _replace(path)
    tools = unreal.AssetToolsHelpers.get_asset_tools()
    seq = tools.create_asset(
        name, folder, unreal.LevelSequence, unreal.LevelSequenceFactoryNew()
    )
    if seq is None:
        raise RuntimeError(f"벤치 시퀀스 생성 실패: {path}")
    seq.set_display_rate(unreal.FrameRate(fps, 1))
    seq.set_tick_resolution(unreal.FrameRate(fps, 1))
    seq.set_playback_start(0)
    seq.set_playback_end(total)
    binding = seq.add_spawnable_from_class(unreal.CameraActor)
    template = binding.get_object_template()
    if template is not None:
        template.camera_component.set_editor_property("field_of_view", room["fov"])
    section = binding.add_track(unreal.MovieScene3DTransformTrack).add_section()
    section.set_range(0, total)
    ch = section.get_all_channels()  # 위치 xyz, 회전 roll·pitch·yaw, 크기 xyz
    linear = unreal.MovieSceneKeyInterpolation.LINEAR
    for f, dp, dyaw in plan["keys"]:
        t = unreal.FrameNumber(f)
        for i, v in enumerate(room["eye_ue"]):
            ch[i].add_key(t, float(v), interpolation=linear)
        ch[3].add_key(t, 0.0, interpolation=linear)
        ch[4].add_key(t, room["pitch"] + dp, interpolation=linear)
        ch[5].add_key(t, room["yaw"] + dyaw, interpolation=linear)
        for i in (6, 7, 8):
            ch[i].add_key(t, 1.0, interpolation=linear)
    cut = seq.add_track(unreal.MovieSceneCameraCutTrack).add_section()
    cut.set_range(0, total)
    cut.set_camera_binding_id(_binding_id(seq, binding))
    _add_markers(seq, room.get("markers", []), fps)
    if not unreal.EditorAssetLibrary.save_asset(path, only_if_is_dirty=False):
        raise RuntimeError(f"벤치 시퀀스 저장 실패: {path}")


def _make_map(plan: dict) -> int:
    """메인 맵 복제 → PlayerStart 슬래브 아래로 → 계획의 고정 카메라 → 저장. 옮긴 PlayerStart 수"""
    map_path, bench_map = plan["source_map"], plan["map"]
    _replace(bench_map)
    dup = unreal.EditorAssetLibrary.duplicate_asset(map_path, bench_map)
    copied = dup is not None
    # 복제가 돌려준 월드를 Python 이 쥐고 있으면 맵을 바꿀 때 "World Memory Leaks" 치명 오류가 남
    del dup
    if not copied:
        raise RuntimeError(f"벤치 맵 복제 실패: {map_path} → {bench_map}")
    unreal.EditorAssetLibrary.save_asset(bench_map, only_if_is_dirty=False)
    unreal.SystemLibrary.collect_garbage()
    uc.open_level(bench_map)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    starts = [a for a in uc.all_actors() if isinstance(a, unreal.PlayerStart)]
    for a in starts:
        loc = a.get_actor_location()
        a.set_actor_location(
            unreal.Vector(loc.x, loc.y, plan["player_start_z"]), False, False
        )
    cam_cls = getattr(unreal, "AutomatedPerfTestStaticCamera", None)
    if cam_cls is None:
        raise RuntimeError(
            "AutomatedPerfTestStaticCamera 클래스 없음: Test.uproject 에 AutomatedPerfTesting 플러그인 켜기"
        )
    for c in plan["cameras"]:
        cam = eas.spawn_actor_from_class(
            cam_cls,
            unreal.Vector(*c["eye_ue"]),
            unreal.Rotator(roll=0.0, pitch=c["pitch"], yaw=c["yaw"]),
        )
        if cam is None:
            raise RuntimeError(f"벤치 카메라 생성 실패: {c['label']}")
        cam.set_actor_label(c["label"])
        cam.set_editor_property("collection_name", c["room"])
        cam.camera_component.set_editor_property("field_of_view", c["fov"])
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.save_current_level():
        raise RuntimeError(f"벤치 맵 저장 실패: {bench_map}")
    return len(starts)


def copy_plan_for_editor(plan: dict) -> str:
    """에디터 Tools 메뉴 실행기의 기본 계획 위치(Saved/LevelBuilder/<Asset>/bench_plan.json)에 사본"""
    dest = os.path.join(
        unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_saved_dir()),
        "LevelBuilder",
        plan["asset"],
        "bench_plan.json",
    )
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)
    return dest


def build(result: dict) -> None:
    plan = load_plan()
    result["editor_plan_copy"] = copy_plan_for_editor(plan)
    for room in plan["rooms"].values():
        _make_sequence(room["sequence"], plan, room)
    removed = _remove_opening_sequences(plan["folder"])
    openings = {
        oid: {
            name: _make_opening_sequence(plan, op, case)
            for name, case in op["cases"].items()
        }
        for oid, op in sorted((plan.get("openings") or {}).items())
    }
    starts = _make_map(plan)
    result.update(
        ok=True,
        map=plan["map"],
        source_map=plan["source_map"],
        player_starts_moved=starts,
        cameras=[c["label"] for c in plan["cameras"]],
        rooms={rid: r["sequence"] for rid, r in plan["rooms"].items()},
        openings=openings,
        removed_opening_sequences=removed,
    )


uc.run_and_quit("bench", build)
