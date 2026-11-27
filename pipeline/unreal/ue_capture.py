"""L_DTSpace 스크린샷 4장(에디터 Python, -RenderOffscreen): 실증실험실·모니터링룸 실내, 천장 숨긴 위 시점, 열림 미리보기.

- 맵 열기 → LI 로드·셰이더 대기 → 예열 프레임 → 카메라별 고해상도 스크린샷 → 파일·천장 밝기 확인 → 종료
- 열림 미리보기: 저장 없이 D1 문짝 ±90°, N2 아래 창짝 기울임(맵 변경은 저장하지 않음)
- 천장 밝기: 실내 사진 위쪽 띠의 평균 휘도(0~255)가 임계값 이하면 실패(1차의 "천장 검게 나옴" 재발 검사)
- 결과: <결과 폴더>/shot.json, PNG 는 <결과 폴더>/shots/. 틱 단계 전체 10분 제한
"""

import math
import os
import struct
import sys
import time
import traceback
import zlib

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ue_common as dc

RES = (1920, 1080)
WARMUP_FRAMES = 600  # Lumen 수렴용
WARMUP_MIN_S = 10.0
SHOT_TIMEOUT_S = 600.0
TOP_EV100 = 11.5  # 천장을 숨겨 해가 바로 드는 위 시점 전용 노출
CEILING_BAND = 0.12  # 실내 사진 위쪽 12 % 띠 = 천장
CEILING_MIN_LUMA = 60.0  # 0~255, 이보다 어두우면 천장 검게 나옴으로 판정(가정 임계값)
CEILING_VIEWS = ("R02_interior", "R01_interior")
CEILING_LABELS = ("Ceiling_R01", "Ceiling_R02")
# 열림 미리보기: 라벨 → (yaw 더함, roll 더함)
OPEN_POSE = {
    "Door_D1_LeafL": (90.0, 0.0),
    "Door_D1_LeafR": (-90.0, 0.0),
    "Window_N2_Sash_00": (0.0, 25.0),
    "Window_N2_Sash_01": (0.0, 25.0),
}


def png_band_luma(path: str, band: float) -> float:
    """8비트 RGB/RGBA PNG 위쪽 band 비율 행의 평균 휘도(Rec.709)"""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"PNG 읽기 실패: 머리 아님 ({path})")
    pos, idat, w = 8, [], 0
    while pos < len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length]
        if ctype == b"IHDR":
            w, h, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", body)
            if depth != 8 or color not in (2, 6) or interlace:
                raise ValueError(
                    f"PNG 읽기 실패: 지원하지 않는 형식 depth={depth} color={color} ({path})"
                )
            bpp = 3 if color == 2 else 4
        elif ctype == b"IDAT":
            idat.append(body)
        pos += 12 + length
    raw = zlib.decompress(b"".join(idat))
    stride = w * bpp
    rows = max(1, int(h * band))
    prev = bytearray(stride)
    total, count = 0.0, 0
    for y in range(rows):
        ftype = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ftype == 1:
                line[i] = (line[i] + a) & 255
            elif ftype == 2:
                line[i] = (line[i] + b) & 255
            elif ftype == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif ftype == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (
                    line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)
                ) & 255
        for x in range(0, stride, bpp * 4):  # 4픽셀마다 표본
            total += 0.2126 * line[x] + 0.7152 * line[x + 1] + 0.0722 * line[x + 2]
            count += 1
        prev = line
    return total / count


def _aim(src: unreal.Vector, dst: unreal.Vector) -> unreal.Rotator:
    dx, dy, dz = dst.x - src.x, dst.y - src.y, dst.z - src.z
    return unreal.Rotator(
        roll=0.0,
        pitch=math.degrees(math.atan2(dz, math.hypot(dx, dy))),
        yaw=math.degrees(math.atan2(dy, dx)),
    )


def _views():
    """(이름, 위치, 회전, FOV, 노출 EV100 또는 None, 천장 숨김, 열림 자세)"""
    v = unreal.Vector
    r02_eye, r02_at = v(920, -40, 170), v(60, -680, 90)
    r01_eye, r01_at = v(920, -980, 170), v(60, -720, 90)
    open_eye, open_at = v(520, -230, 170), v(60, -600, 110)
    top_eye = v(476.5, -497.5, 4000.0)  # 슬래브 가운데 위 40 m, 북쪽이 화면 위(yaw −90)
    return [
        ("R02_interior", r02_eye, _aim(r02_eye, r02_at), 90.0, None, False, False),
        ("R01_interior", r01_eye, _aim(r01_eye, r01_at), 90.0, None, False, False),
        (
            "top",
            top_eye,
            unreal.Rotator(roll=0.0, pitch=-90.0, yaw=-90.0),
            30.0,
            TOP_EV100,
            True,
            False,
        ),
        ("open_preview", open_eye, _aim(open_eye, open_at), 80.0, None, False, True),
    ]


class ShotRunner:
    def __init__(self):
        self.result = {"ok": False, "shots": {}}
        self.out_dir = str(dc.build_dir() / "shots")
        os.makedirs(self.out_dir, exist_ok=True)
        self.start = time.monotonic()
        self.frames = 0
        self.queue = []
        self.task = None
        self.current = None
        self.handle = None
        self.li = None
        self.actors = {}
        self.busy = (
            False  # finish_loading_before_screenshot 가 Slate 틱을 돌려 콜백이 재진입함
        )

    def setup(self) -> None:
        dc.open_level(dc.MAP_PATH)
        # 무인 실행은 확장성 Low(GlobalIlluminationQuality 0 → r.Lumen.DiffuseIndirect.Allow 0)라 Lumen GI 가 꺼짐
        # (벽이 하늘색, 아래 향한 천장이 검게 나오던 원인) → 촬영 동안 Epic
        world = unreal.get_editor_subsystem(
            unreal.UnrealEditorSubsystem
        ).get_editor_world()
        unreal.SystemLibrary.execute_console_command(world, "scalability 3")
        lis = [a for a in dc.all_actors() if type(a) is unreal.LevelInstance]
        if len(lis) != 1:
            raise RuntimeError(f"LI 액터 수 {len(lis)}")
        self.li = lis[0]
        eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        for name, loc, rot, fov, ev, hide_ceiling, open_pose in _views():
            cam = eas.spawn_actor_from_class(unreal.CameraActor, loc, rot)
            cam.set_actor_label(f"ShotCam_{name}")
            comp = cam.camera_component
            comp.set_editor_property("field_of_view", fov)
            comp.set_editor_property("constrain_aspect_ratio", False)
            if ev is not None:
                pp = comp.post_process_settings
                pp.set_editor_property("override_auto_exposure_min_brightness", True)
                pp.set_editor_property("override_auto_exposure_max_brightness", True)
                pp.set_editor_property("auto_exposure_min_brightness", ev)
                pp.set_editor_property("auto_exposure_max_brightness", ev)
                comp.set_editor_property("post_process_settings", pp)
                comp.set_editor_property("post_process_blend_weight", 1.0)
            self.queue.append((name, cam, hide_ceiling, open_pose))

    def _collect_li_actors(self) -> bool:
        if not self.li.is_loaded():
            return False
        by_label = {a.get_actor_label(): a for a in dc.space_actors()}
        need = (*CEILING_LABELS, *OPEN_POSE)
        if any(n not in by_label for n in need):
            return False
        self.actors = by_label
        unreal.AutomationLibrary.finish_loading_before_screenshot()
        return True

    def tick(self, _dt: float) -> None:
        if self.busy:
            return
        self.busy = True
        try:
            self._tick()
        finally:
            self.busy = False

    def _tick(self) -> None:
        try:
            if time.monotonic() - self.start > SHOT_TIMEOUT_S:
                raise TimeoutError(f"스크린샷 단계 {SHOT_TIMEOUT_S:.0f}s 초과")
            if not self.actors and not self._collect_li_actors():
                return
            self.frames += 1
            if (
                self.frames < WARMUP_FRAMES
                or time.monotonic() - self.start < WARMUP_MIN_S
            ):
                return
            if self.task is not None:
                if not self.task.is_task_done():
                    return
                self._finish_current()
            if self.queue:
                self._start_next()
                return
            shots = self.result["shots"].values()
            self.result["ok"] = all(s.get("ok") for s in shots) and len(
                self.result["shots"]
            ) == len(_views())
            self._end()
        except Exception:  # noqa: BLE001 — 에디터·블렌더 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
            self.result["error"] = traceback.format_exc()
            self._end()

    def _set_open_pose(self, opened: bool) -> dict:
        applied = {}
        for label, (dyaw, droll) in OPEN_POSE.items():
            a = self.actors[label]
            base = a.get_actor_rotation()
            sign = 1.0 if opened else -1.0
            want = unreal.Rotator(
                roll=base.roll + sign * droll,
                pitch=base.pitch,
                yaw=base.yaw + sign * dyaw,
            )
            a.set_actor_rotation(want, False)
            got = a.get_actor_rotation()
            applied[label] = (
                abs(((got.yaw - want.yaw) + 180) % 360 - 180) < 0.1
                and abs(got.roll - want.roll) < 0.1
            )
        return applied

    def _start_next(self) -> None:
        name, cam, hide_ceiling, open_pose = self.queue.pop(0)
        for lbl in CEILING_LABELS:
            self.actors[lbl].static_mesh_component.set_visibility(not hide_ceiling)
        if open_pose:
            self.result["open_pose_applied"] = self._set_open_pose(True)
        path = os.path.join(self.out_dir, f"dtspace_{name}.png")
        if os.path.exists(path):
            os.remove(path)
        unreal.AutomationLibrary.finish_loading_before_screenshot()
        self.task = unreal.AutomationLibrary.take_high_res_screenshot(
            RES[0], RES[1], path, camera=cam, delay=4.0
        )
        if self.task is None or not self.task.is_valid_task():
            raise RuntimeError(f"스크린샷 작업 생성 실패: {name}")
        self.current = (name, path, time.monotonic())
        unreal.log(f"DTSpace 스크린샷 요청: {name}")
        self.frames = WARMUP_FRAMES - 30  # 시점 바뀐 뒤 몇 프레임 더 수렴

    def _finish_current(self) -> None:
        name, path, t0 = self.current
        unreal.log(f"DTSpace 스크린샷 완료 판정: {name} 파일={os.path.isfile(path)}")
        ok = os.path.isfile(path) and os.path.getsize(path) > 0
        shot = {
            "path": path,
            "ok": ok,
            "seconds": round(time.monotonic() - t0, 1),
            "bytes": os.path.getsize(path) if ok else 0,
        }
        if ok and name in CEILING_VIEWS:
            luma = png_band_luma(path, CEILING_BAND)
            shot["ceiling_luma"] = round(luma, 1)
            if luma < CEILING_MIN_LUMA:
                shot["ok"] = False
                shot["why"] = f"천장 띠 평균 휘도 {luma:.1f} < {CEILING_MIN_LUMA}"
        self.result["shots"][name] = shot
        self.task = None
        self.current = None

    def _end(self) -> None:
        if self.handle is not None:
            unreal.unregister_slate_post_tick_callback(self.handle)
            self.handle = None
        self.result["frames_total_s"] = round(time.monotonic() - self.start, 1)
        dc.write_result("capture", self.result)
        unreal.EditorPythonScripting.set_keep_python_script_alive(False)
        dc.quit_editor()


_runner = ShotRunner()
try:
    # -ExecutePythonScript 는 스크립트가 끝나면 바로 에디터를 닫으므로 틱 콜백 동안 살려 둠
    unreal.EditorPythonScripting.set_keep_python_script_alive(True)
    _runner.setup()
    _runner.handle = unreal.register_slate_post_tick_callback(_runner.tick)
except Exception:  # noqa: BLE001 — 에디터·블렌더 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
    _runner.result["error"] = traceback.format_exc()
    _runner._end()
