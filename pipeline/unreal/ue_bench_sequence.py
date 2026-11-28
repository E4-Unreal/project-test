"""방별 성능·화질 테스트 준비(에디터 Python): 엔진 AutomatedPerfTesting 플러그인이 돌릴 시퀀스·벤치 맵·고정 카메라 생성.

- 방마다 카메라 시퀀스 LS_<AssetName>_Bench_<방>: 예열 정지 → 정면 정지 → 좌우 회전 → 멈춤 → 올려다보기
  → 올려다본 채 회전 → 멈춤(플러그인 Sequence 테스트가 재생·CSV 기록)
- 벤치 맵 L_<AssetName>_Bench: 메인 맵 복제. PlayerStart 를 슬래브 아래로 옮겨 기본 폰(구)이 화면에 안 나오게 하고,
  방마다 고정 카메라(AutomatedPerfTestStaticCamera: <방>_front, <방>_lookup)를 둠(플러그인 Static Camera 테스트가
  카메라마다 기록·스크린샷). 메인 맵은 바꾸지 않음
- 방 시점: 그 방 안에 눈이 있는 첫 실내 촬영 시점(view, open 아님), 없으면 방 가운데 1.6 m 에서 긴 축 방향
- 레벨 단계가 공간 폴더를 지우므로 bench 때마다 다시 만들고 저장소에는 넣지 않음(.gitignore)
- 결과: SPACE_BUILD_DIR/results/bench.json(맵, 방별 시퀀스·구간 s·카메라 라벨)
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
DEFAULT_EYE_Z = 1.6  # 촬영 시점 없는 방의 눈높이(m)
PLAYER_START_Z = -5000.0  # 벤치 맵 PlayerStart 높이(cm, 슬래브 아래)
# (구간 이름, 길이 s, 끝 자세 변화(pitch, yaw) 누적). 정지 구간은 변화 0
SEGMENTS = (
    (
        "warmup",
        10.0,
        (0.0, 0.0),
    ),  # 셰이더·Lumen 수렴, 통계에서 뺌(플러그인 시작 지연 5 s 와 별도)
    ("front_still", 2.0, (0.0, 0.0)),
    ("front_turn", 2.0, (0.0, TURN_YAW)),
    ("front_settle", 6.0, (0.0, 0.0)),  # 멈춘 뒤 회복을 보려고 길게
    ("tilt_up", 1.0, (LOOKUP_PITCH, 0.0)),
    ("lookup_still", 2.0, (0.0, 0.0)),
    ("lookup_turn", 2.0, (0.0, TURN_YAW)),
    ("lookup_settle", 6.0, (0.0, 0.0)),
)


def _aim(eye, at) -> tuple[float, float]:
    dx, dy, dz = at[0] - eye[0], at[1] - eye[1], at[2] - eye[2]
    return math.degrees(math.atan2(dz, math.hypot(dx, dy))), math.degrees(
        math.atan2(dy, dx)
    )


def room_views(model) -> dict:
    """방 id → (시점 이름, 눈 UE cm, pitch, yaw, fov)"""
    out = {}
    views = [c for c in model.captures if c.kind == "view" and not c.open]
    for rid, r in model.rooms.items():
        hit = next(
            (c for c in views if r.x0 <= c.eye[0] <= r.x1 and r.y0 <= c.eye[1] <= r.y1),
            None,
        )
        if hit is not None:
            eye = uc.to_ue(*hit.eye)
            pitch, yaw = _aim(eye, uc.to_ue(*hit.at))
            out[rid] = (hit.name, eye, pitch, yaw, float(hit.fov))
            continue
        cx, cy = r.center()
        long_x = (r.x1 - r.x0) >= (r.y1 - r.y0)
        at = (r.x1, cy, DEFAULT_EYE_Z) if long_x else (cx, r.y1, DEFAULT_EYE_Z)
        eye = uc.to_ue(cx, cy, DEFAULT_EYE_Z)
        pitch, yaw = _aim(eye, uc.to_ue(*at))
        out[rid] = (f"{rid}_center", eye, pitch, yaw, 90.0)
    return out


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


def _make_sequence(folder: str, name: str, eye, pitch0: float, yaw0: float, fov: float):
    path = f"{folder}/{name}"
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
        template.camera_component.set_editor_property("field_of_view", fov)
    section = binding.add_track(unreal.MovieScene3DTransformTrack).add_section()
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
    cut = seq.add_track(unreal.MovieSceneCameraCutTrack).add_section()
    cut.set_range(0, total)
    cut.set_camera_binding_id(_binding_id(seq, binding))
    if not unreal.EditorAssetLibrary.save_asset(path, only_if_is_dirty=False):
        raise RuntimeError(f"벤치 시퀀스 저장 실패: {path}")
    return path, ranges


def _make_map(map_path: str, bench_map: str, views: dict) -> list:
    """메인 맵 복제 → PlayerStart 슬래브 아래로 → 방마다 고정 테스트 카메라 → 저장. 카메라 라벨 목록"""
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
        a.set_actor_location(unreal.Vector(loc.x, loc.y, PLAYER_START_Z), False, False)
    cam_cls = getattr(unreal, "AutomatedPerfTestStaticCamera", None)
    if cam_cls is None:
        raise RuntimeError(
            "AutomatedPerfTestStaticCamera 클래스 없음: Test.uproject 에 AutomatedPerfTesting 플러그인 켜기"
        )
    labels = []
    for rid, (_, eye, pitch, yaw, fov) in views.items():
        for kind, p in (("front", pitch), ("lookup", LOOKUP_PITCH)):
            cam = eas.spawn_actor_from_class(
                cam_cls,
                unreal.Vector(*eye),
                unreal.Rotator(roll=0.0, pitch=p, yaw=yaw),
            )
            if cam is None:
                raise RuntimeError(f"벤치 카메라 생성 실패: {rid}_{kind}")
            label = f"{rid}_{kind}"
            cam.set_actor_label(label)
            cam.set_editor_property("collection_name", rid)
            cam.camera_component.set_editor_property("field_of_view", fov)
            labels.append(label)
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.save_current_level():
        raise RuntimeError(f"벤치 맵 저장 실패: {bench_map}")
    return labels, len(starts)


def build(result: dict) -> None:
    model = uc.load_model()
    paths = uc.SpacePaths(model)
    a = model.config.asset_name
    folder = f"{paths.root}/Bench"
    views = room_views(model)
    rooms = {}
    for rid, (vname, eye, pitch, yaw, fov) in views.items():
        seq_path, ranges = _make_sequence(
            folder, f"LS_{a}_Bench_{rid}", eye, pitch, yaw, fov
        )
        rooms[rid] = {
            "sequence": seq_path,
            "view": vname,
            "eye_ue": list(eye),
            "pitch_yaw": [round(pitch, 2), round(yaw, 2)],
            "fov": fov,
            "segments_s": ranges,
        }
    bench_map = f"{folder}/L_{a}_Bench"
    cameras, starts = _make_map(paths.map_path, bench_map, views)
    result.update(
        ok=True,
        map=bench_map,
        source_map=paths.map_path,
        player_starts_moved=starts,
        cameras=cameras,
        rooms=rooms,
        fps=FPS,
    )


uc.run_and_quit("bench", build)
