"""공간 메인 맵 촬영(에디터 Python, -RenderOffscreen): 모델의 촬영 시점(scene.yaml captures 또는 자동 시점).

- 맵 열기 → LI 로드·셰이더 대기 → 예열 프레임 → 시점별 고해상도 스크린샷 → 파일·천장 밝기 확인 → 종료
- 실내 시점(view, 열림 아님)은 SPACE_CAPTURE_SCALABILITY(기본 3, 예: 0,1,2,3,4) 단계마다 <시점>_sg<n>.png, 끝나면 확장성 원래 값 복원
- kind=top 시점은 천장을 숨기고 위에서 내려다봄(북쪽이 화면 위). open=true 시점은 저장 없이 문짝·창짝을 연 자세
- 천장 밝기: 실내 시점 사진 위쪽 띠의 평균 휘도(0~255). 기본 단계(3)에서 임계값 미만이면 실패, 다른 단계는 기록만
- 결과: SPACE_BUILD_DIR/results/capture.json, PNG 는 SPACE_BUILD_DIR/shots/. 틱 단계 전체 시간 제한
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
import ue_common as uc

RES = (1920, 1080)
WARMUP_FRAMES = 600  # Lumen 수렴용
WARMUP_MIN_S = 10.0
SETTLE_FRAMES = 30  # 시점·자세 바꾼 뒤 더 기다리는 프레임
SHOT_TIMEOUT_S = 900.0
TOP_HEIGHT_M = 40.0
TOP_FOV = 30.0
CEILING_BAND = 0.12  # 실내 사진 위쪽 12 % 띠 = 천장
CEILING_MIN_LUMA = 60.0  # 0~255, 이보다 어두우면 천장 검게 나옴으로 판정(가정 임계값)
DEFAULT_SCALABILITY = 3  # Epic. 무인 실행 기본값 Low 는 Lumen GI 가 꺼짐
SG_SETTLE_FRAMES = 300  # 확장성 바꾼 뒤 Lumen 다시 수렴할 때까지 기다리는 프레임


def png_band_luma(path: str, band: float) -> float:
    """8비트 RGB/RGBA PNG 위쪽 band 비율 행의 평균 휘도(Rec.709)"""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"PNG 읽기 실패: 머리 아님 ({path})")
    pos, idat, w, h, bpp = 8, [], 0, 0, 3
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


def plan_views(model) -> list:
    """모델 촬영 시점 → (이름, 위치, 회전, FOV, EV100, 천장 숨김, 열림, 천장 밝기 검사)"""
    out = []
    xs = [r.x0 for r in model.rooms.values()] + [r.x1 for r in model.rooms.values()]
    ys = [r.y0 for r in model.rooms.values()] + [r.y1 for r in model.rooms.values()]
    for c in model.captures:
        if c.kind == "top":
            cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
            eye = unreal.Vector(*uc.to_ue(cx, cy, TOP_HEIGHT_M))
            rot = unreal.Rotator(roll=0.0, pitch=-90.0, yaw=-90.0)  # 북쪽이 화면 위
            out.append((c.name, eye, rot, TOP_FOV, c.ev100, True, False, False))
            continue
        eye, at = unreal.Vector(*uc.to_ue(*c.eye)), unreal.Vector(*uc.to_ue(*c.at))
        out.append(
            (c.name, eye, _aim(eye, at), c.fov, c.ev100, False, c.open, not c.open)
        )
    return out


SG_CVARS = (
    "sg.ViewDistanceQuality",
    "sg.AntiAliasingQuality",
    "sg.ShadowQuality",
    "sg.GlobalIlluminationQuality",
    "sg.ReflectionQuality",
    "sg.PostProcessQuality",
    "sg.TextureQuality",
    "sg.EffectsQuality",
    "sg.FoliageQuality",
    "sg.ShadingQuality",
    "sg.LandscapeQuality",
)


def scalability_levels() -> list[int]:
    """SPACE_CAPTURE_SCALABILITY('3' 또는 '0,1,2,3,4') → 단계 목록"""
    text = os.environ.get("SPACE_CAPTURE_SCALABILITY", "").strip() or str(
        DEFAULT_SCALABILITY
    )
    levels = [int(v) for v in text.split(",") if v.strip()]
    if not levels or any(v < 0 or v > 4 for v in levels):
        raise ValueError(
            f"SPACE_CAPTURE_SCALABILITY 읽기 실패: {text!r}(0~4, 쉼표 목록)"
        )
    return levels


class ShotRunner:
    """촬영 큐: 실내 시점은 확장성 단계마다 <시점>_sg<n>.png, 나머지 시점은 기본 단계 한 장"""

    def __init__(self):
        self.result = {"ok": False, "shots": {}}
        self.model = uc.load_model()
        self.paths = uc.SpacePaths(self.model)
        self.out_dir = uc.build_dir() / "shots"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        for old in self.out_dir.glob("*.png"):  # 묵은 사진이 새 결과로 오해되지 않게
            old.unlink()
        self.levels = scalability_levels()
        self.base_level = (
            DEFAULT_SCALABILITY
            if DEFAULT_SCALABILITY in self.levels
            else self.levels[-1]
        )
        self.start = time.monotonic()
        self.frames = 0
        self.queue = []
        self.planned = 0
        self.task = None
        self.current = None
        self.handle = None
        self.li = None
        self.world = None
        self.actors = {}
        self.ceilings = []
        self.sg_now = None
        self.sg_saved = {}
        self.settle_since_change = 0
        self.busy = (
            False  # finish_loading_before_screenshot 가 Slate 틱을 돌려 콜백이 재진입함
        )

    def setup(self) -> None:
        uc.open_level(self.paths.map_path)
        self.world = unreal.get_editor_subsystem(
            unreal.UnrealEditorSubsystem
        ).get_editor_world()
        # 시작 전 확장성 값(끝나면 되돌려 Saved/Config 사용자 설정을 바꾸지 않음)
        self.sg_saved = {
            cv: unreal.SystemLibrary.get_console_variable_int_value(cv)
            for cv in SG_CVARS
        }
        lis = [a for a in uc.all_actors() if type(a) is unreal.LevelInstance]
        if len(lis) != 1:
            raise RuntimeError(f"LI 액터 수 {len(lis)}")
        self.li = lis[0]
        eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        for name, loc, rot, fov, ev, hide_ceiling, open_pose, interior in plan_views(
            self.model
        ):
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
            for sg in self.levels if interior else [self.base_level]:
                self.queue.append(
                    {
                        "name": f"{name}_sg{sg}" if interior else name,
                        "view": name,
                        "cam": cam,
                        "hide_ceiling": hide_ceiling,
                        "open": open_pose,
                        "interior": interior,
                        "sg": sg,
                    }
                )
        # 같은 단계끼리 모아 확장성 전환 횟수를 줄임(기본 단계 먼저)
        self.queue.sort(key=lambda it: (it["sg"] != self.base_level, it["sg"]))
        self.planned = len(self.queue)

    def _set_scalability(self, level: int) -> None:
        # 무인 실행은 확장성 Low(GlobalIlluminationQuality 0 → Lumen GI 꺼짐, 아래 향한 천장이 검게 나옴)
        unreal.SystemLibrary.execute_console_command(self.world, f"scalability {level}")
        self.sg_now = level
        self.settle_since_change = 0

    def _restore_scalability(self) -> dict:
        for cv, v in self.sg_saved.items():
            unreal.SystemLibrary.execute_console_command(self.world, f"{cv} {v}")
        got = {
            cv: unreal.SystemLibrary.get_console_variable_int_value(cv)
            for cv in SG_CVARS
        }
        return {"saved": self.sg_saved, "after": got, "restored": got == self.sg_saved}

    def _collect_li_actors(self) -> bool:
        if not self.li.is_loaded():
            return False
        by_label = {
            a.get_actor_label(): a for a in uc.space_actors(self.paths.space_id)
        }
        if len(by_label) < len(self.model.placements):
            return False
        self.actors = by_label
        self.ceilings = [
            by_label[p.label] for p in self.model.placements if p.kind == "ceiling"
        ]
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
                raise TimeoutError(f"촬영 단계 {SHOT_TIMEOUT_S:.0f}s 초과")
            if not self.actors and not self._collect_li_actors():
                return
            self.frames += 1
            self.settle_since_change += 1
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
                if self.queue[0]["sg"] != self.sg_now:
                    self._set_scalability(self.queue[0]["sg"])
                    self.frames = (
                        WARMUP_FRAMES - SG_SETTLE_FRAMES
                    )  # 단계 바꾼 뒤 Lumen 다시 수렴
                    return
                self._start_next()
                return
            shots = self.result["shots"].values()
            self.result["ok"] = (
                all(s.get("ok") for s in shots)
                and len(self.result["shots"]) == self.planned
                and all(self.result.get("open_pose_applied", {}).values())
            )
            self._end()
        except Exception:  # noqa: BLE001 — 에디터 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
            self.result["error"] = traceback.format_exc()
            self._end()

    def _set_open_pose(self, opened: bool) -> dict:
        """모든 문짝·창짝을 모델의 열린 자세로(opened=False 면 되돌림)"""
        applied = {}
        sign = 1.0 if opened else -1.0
        for p in self.model.placements:
            if p.open is None:
                continue
            a = self.actors.get(p.label)
            applied[p.label] = a is not None and uc.apply_pose(a, p.open, sign)
        return applied

    def _start_next(self) -> None:
        it = self.queue.pop(0)
        for a in self.ceilings:
            a.static_mesh_component.set_visibility(not it["hide_ceiling"])
        if it["open"]:
            self.result["open_pose_applied"] = self._set_open_pose(True)
        path = str(self.out_dir / f"{it['name']}.png")
        if os.path.exists(path):
            os.remove(path)
        unreal.AutomationLibrary.finish_loading_before_screenshot()
        self.task = unreal.AutomationLibrary.take_high_res_screenshot(
            RES[0], RES[1], path, camera=it["cam"], delay=4.0
        )
        if self.task is None or not self.task.is_valid_task():
            raise RuntimeError(f"스크린샷 작업 생성 실패: {it['name']}")
        it.update(
            path=path, t0=time.monotonic(), settle_frames=self.settle_since_change
        )
        self.current = it
        unreal.log(f"공간 스크린샷 요청: {it['name']}")
        self.frames = WARMUP_FRAMES - SETTLE_FRAMES

    def _finish_current(self) -> None:
        it = self.current
        path = it["path"]
        ok = os.path.isfile(path) and os.path.getsize(path) > 0
        shot = {
            "path": path,
            "ok": ok,
            "view": it["view"],
            "scalability": it["sg"],
            "frames_after_scalability_change": it["settle_frames"],
            "seconds": round(time.monotonic() - it["t0"], 1),
            "bytes": os.path.getsize(path) if ok else 0,
        }
        if ok and it["interior"]:
            luma = png_band_luma(path, CEILING_BAND)
            shot["ceiling_luma"] = round(luma, 1)
            # 낮은 단계는 Lumen GI 가 꺼져 천장이 어두운 게 정상이라 기준은 기본 단계에서만 적용
            if it["sg"] == self.base_level and luma < CEILING_MIN_LUMA:
                shot["ok"] = False
                shot["why"] = f"천장 띠 평균 휘도 {luma:.1f} < {CEILING_MIN_LUMA}"
            table = self.result.setdefault("ceiling_luma", {}).setdefault(
                it["view"], {}
            )
            table[str(it["sg"])] = shot["ceiling_luma"]
        if it["open"]:
            self._set_open_pose(False)
        self.result["shots"][it["name"]] = shot
        self.task = None
        self.current = None

    def _end(self) -> None:
        if self.handle is not None:
            unreal.unregister_slate_post_tick_callback(self.handle)
            self.handle = None
        self.result["frames_total_s"] = round(time.monotonic() - self.start, 1)
        try:
            self.result["scalability"] = {
                "levels": self.levels,
                "base": self.base_level,
            }
            if self.world is not None and self.sg_saved:
                self.result["scalability"].update(self._restore_scalability())
                if not self.result["scalability"]["restored"]:
                    self.result["ok"] = False
        finally:
            try:
                uc.write_result("capture", self.result)
            finally:
                unreal.EditorPythonScripting.set_keep_python_script_alive(False)
                uc.quit_editor()


_runner = None
try:
    # -ExecutePythonScript 는 스크립트가 끝나면 바로 에디터를 닫으므로 틱 콜백 동안 살려 둠
    unreal.EditorPythonScripting.set_keep_python_script_alive(True)
    _runner = ShotRunner()
    _runner.setup()
    _runner.handle = unreal.register_slate_post_tick_callback(_runner.tick)
except Exception:  # noqa: BLE001 — 에디터 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
    if _runner is None:
        uc.write_result("capture", {"ok": False, "error": traceback.format_exc()})
        unreal.EditorPythonScripting.set_keep_python_script_alive(False)
        uc.quit_editor()
    else:
        _runner.result["error"] = traceback.format_exc()
        _runner._end()
