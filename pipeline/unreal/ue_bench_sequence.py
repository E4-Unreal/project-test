"""성능·화질 비교용 벤치 맵 생성(에디터 Python): 메인 맵 사본 + 자동 재생 카메라 시퀀스.

- 시퀀스: 첫 실내 시점에서 예열 정지 → 정면 정지 → 좌우 회전 → 멈춤 → 올려다보기 → 올려다본 채 회전 → 멈춤, 끝 자세 유지
- 벤치 맵: /Game/Spaces/<AssetName>/Bench/L_<AssetName>_Bench(메인 맵 복제 + LevelSequenceActor 자동 재생).
  게임 모드로 열면 시퀀스가 실시간으로 돌아 회전 중 프레임 시간을 그대로 잴 수 있음(무비 캡처는 고정 시간 간격·추가 비용이라 안 씀)
- 레벨 단계가 공간 폴더를 지우므로 bench 때마다 다시 만들고 저장소에는 넣지 않음(.gitignore)
- 결과: SPACE_BUILD_DIR/results/bench.json(맵·시퀀스 경로, 구간별 시간 범위 s)
"""

import math
import os
import sys

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ue_common as uc

FPS = 30  # 시퀀스 표시 프레임률(재생은 실시간)
LOOKUP_PITCH = 60.0  # 올려다보기(도)
TURN_YAW = 90.0  # 회전 구간마다 돌리는 각도(도)
# (구간 이름, 길이 s, 끝 자세 변화(pitch, yaw) 누적). 정지 구간은 변화 0
SEGMENTS = (
    ("warmup", 20.0, (0.0, 0.0)),  # 셰이더·Lumen 수렴, 측정에서 뺌
    ("front_still", 2.0, (0.0, 0.0)),
    ("front_turn", 2.0, (0.0, TURN_YAW)),
    ("front_settle", 2.0, (0.0, 0.0)),
    ("tilt_up", 1.0, (LOOKUP_PITCH, 0.0)),
    ("lookup_still", 2.0, (0.0, 0.0)),
    ("lookup_turn", 2.0, (0.0, TURN_YAW)),
    ("lookup_settle", 2.0, (0.0, 0.0)),
)


def _aim(eye, at) -> tuple[float, float]:
    dx, dy, dz = at[0] - eye[0], at[1] - eye[1], at[2] - eye[2]
    return math.degrees(math.atan2(dz, math.hypot(dx, dy))), math.degrees(
        math.atan2(dy, dx)
    )


def _keys():
    """구간 끝마다 (프레임, pitch 변화, yaw 변화) 키, 구간 범위(s), 전체 프레임"""
    t, pitch, yaw = 0.0, 0.0, 0.0
    keys = [(0, pitch, yaw)]
    ranges = {}
    for name, dur, (dp, dyaw) in SEGMENTS:
        ranges[name] = [t, t + dur]
        t += dur
        pitch += dp
        yaw += dyaw
        keys.append((round(t * FPS), pitch, yaw))
    return keys, ranges, round(t * FPS)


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


def _make_sequence(path: str, folder: str, name: str, c, eye):
    pitch0, yaw0 = _aim(eye, uc.to_ue(*c.at))
    keys, ranges, total = _keys()
    _replace(path)
    tools = unreal.AssetToolsHelpers.get_asset_tools()
    seq = tools.create_asset(
        name, folder, unreal.LevelSequence, unreal.LevelSequenceFactoryNew()
    )
    if seq is None:
        raise RuntimeError(f"벤치 시퀀스 생성 실패: {path}")
    seq.set_display_rate(unreal.FrameRate(FPS, 1))
    seq.set_tick_resolution(unreal.FrameRate(FPS, 1))
    seq.set_playback_start(0)
    seq.set_playback_end(total)

    binding = seq.add_spawnable_from_class(unreal.CameraActor)
    template = binding.get_object_template()
    if template is not None:
        template.camera_component.set_editor_property("field_of_view", float(c.fov))
    track = binding.add_track(unreal.MovieScene3DTransformTrack)
    section = track.add_section()
    section.set_range(0, total)
    ch = section.get_all_channels()  # 위치 xyz, 회전 roll·pitch·yaw, 크기 xyz
    linear = unreal.MovieSceneKeyInterpolation.LINEAR
    for f, dp, dyaw in keys:
        t = unreal.FrameNumber(f)
        for i, v in enumerate(eye):
            ch[i].add_key(t, float(v), interpolation=linear)
        ch[3].add_key(t, 0.0, interpolation=linear)
        ch[4].add_key(t, pitch0 + dp, interpolation=linear)
        ch[5].add_key(t, yaw0 + dyaw, interpolation=linear)
        for i in (6, 7, 8):
            ch[i].add_key(t, 1.0, interpolation=linear)

    cut_track = seq.add_track(unreal.MovieSceneCameraCutTrack)
    cut = cut_track.add_section()
    cut.set_range(0, total)
    cut.set_camera_binding_id(_binding_id(seq, binding))
    if not unreal.EditorAssetLibrary.save_asset(path, only_if_is_dirty=False):
        raise RuntimeError(f"벤치 시퀀스 저장 실패: {path}")
    return seq, ranges, total, (pitch0, yaw0)


def _make_map(map_path: str, bench_map: str, seq) -> None:
    """메인 맵 복제 → 자동 재생 LevelSequenceActor(끝 자세 유지) → 저장"""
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
    actor = eas.spawn_actor_from_class(
        unreal.LevelSequenceActor, unreal.Vector(0, 0, 0)
    )
    if actor is None:
        raise RuntimeError("벤치 LevelSequenceActor 생성 실패")
    actor.set_actor_label("BenchSequence")
    actor.set_sequence(seq)
    ps = actor.get_editor_property("playback_settings")
    ps.set_editor_property("auto_play", True)
    ps.set_editor_property("pause_at_end", True)
    actor.set_editor_property("playback_settings", ps)
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.save_current_level():
        raise RuntimeError(f"벤치 맵 저장 실패: {bench_map}")


def build(result: dict) -> None:
    model = uc.load_model()
    paths = uc.SpacePaths(model)
    views = [c for c in model.captures if c.kind == "view" and not c.open]
    if not views:
        raise RuntimeError("벤치 생성 실패: 실내 시점(view, open 아님) 없음")
    c = views[0]
    eye = uc.to_ue(*c.eye)
    a = model.config.asset_name
    folder = f"{paths.root}/Bench"
    seq_path = f"{folder}/LS_{a}_Bench"
    bench_map = f"{folder}/L_{a}_Bench"
    seq, ranges, total, start = _make_sequence(
        seq_path, folder, f"LS_{a}_Bench", c, eye
    )
    _make_map(paths.map_path, bench_map, seq)
    result.update(
        ok=True,
        sequence=seq_path,
        map=bench_map,
        source_map=paths.map_path,
        fps=FPS,
        frames=total,
        duration_s=ranges[SEGMENTS[-1][0]][1],
        segments_s=ranges,
        view=c.name,
        fov=c.fov,
        eye_ue=list(eye),
        start_pitch_yaw=[round(start[0], 2), round(start[1], 2)],
    )


uc.run_and_quit("bench", build)
