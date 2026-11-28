"""공간 메인 맵 촬영(에디터 Python, -RenderOffscreen): 모델의 촬영 시점(scene.yaml captures 또는 자동 시점).

- 맵 열기 → LI 로드·셰이더 대기 → 예열 프레임 → 시점별 고해상도 스크린샷 → 파일·천장 밝기 확인 → 종료
- 실내 시점(view, 열림 아님)은 SPACE_CAPTURE_SCALABILITY(기본 3, 예: 0,1,2,3,4) 단계마다 <시점>_sg<n>.png, 끝나면 확장성 원래 값 복원
- kind=top 시점은 위에서 내려다봄(북쪽이 화면 위). open=true 시점은 저장 없이 문짝·창짝을 연 자세
- 시점마다 hide 의 토글 그룹만 숨김(uc.set_group_visible, 저장 없음). 그룹 상태가 바뀌면 Lumen 다시 수렴할 때까지 대기,
  끝나면 모든 그룹을 다시 켬
- 토글 검사: 같은 시점에서 숨김만 포함 관계로 다른 사진 쌍(예: top_closed·top)의 평균 절대 차이가 기준 이상
  (천장 차이는 10/255, 그 밖은 같은 설정 두 장 차이의 3배, shot_image.toggle_min)
- 천장 밝기: 실내 시점 사진 위쪽 띠의 평균 휘도(0~255). 기본 단계(3)에서 임계값 미만이면 실패, 다른 단계는 기록만
- 결과: SPACE_BUILD_DIR/results/capture.json, PNG 는 SPACE_BUILD_DIR/shots/. 틱 단계 전체 시간 제한
"""

import math
import os
import sys
import time
import traceback

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_image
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


def _aim(src: unreal.Vector, dst: unreal.Vector) -> unreal.Rotator:
    dx, dy, dz = dst.x - src.x, dst.y - src.y, dst.z - src.z
    return unreal.Rotator(
        roll=0.0,
        pitch=math.degrees(math.atan2(dz, math.hypot(dx, dy))),
        yaw=math.degrees(math.atan2(dy, dx)),
    )


def plan_views(model) -> list:
    """모델 촬영 시점 → (이름, 위치, 회전, FOV, EV100, 숨길 그룹, 열림, 천장 밝기 검사, 시점 키)"""
    out = []
    xs = [r.x0 for r in model.rooms.values()] + [r.x1 for r in model.rooms.values()]
    ys = [r.y0 for r in model.rooms.values()] + [r.y1 for r in model.rooms.values()]
    for c in model.captures:
        if c.kind == "top":
            cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
            eye = unreal.Vector(*uc.to_ue(cx, cy, TOP_HEIGHT_M))
            rot = unreal.Rotator(roll=0.0, pitch=-90.0, yaw=-90.0)  # 북쪽이 화면 위
            key = ("top", c.ev100)
            out.append((c.name, eye, rot, TOP_FOV, c.ev100, c.hide, False, False, key))
            continue
        eye, at = unreal.Vector(*uc.to_ue(*c.eye)), unreal.Vector(*uc.to_ue(*c.at))
        key = ("view", c.eye, c.at, c.fov, c.ev100, c.open)
        out.append(
            (
                c.name,
                eye,
                _aim(eye, at),
                c.fov,
                c.ev100,
                c.hide,
                c.open,
                not c.open,
                key,
            )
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
        self.hidden_now = None
        self.pairs = []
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
        self.sg_saved = read_cvars(SG_CVARS)
        lis = [a for a in uc.all_actors() if type(a) is unreal.LevelInstance]
        if len(lis) != 1:
            raise RuntimeError(f"LI 액터 수 {len(lis)}")
        self.li = lis[0]
        eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        singles = []
        for name, loc, rot, fov, ev, hide, open_pose, interior, key in plan_views(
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
                        "hide": tuple(hide),
                        "open": open_pose,
                        "interior": interior,
                        "sg": sg,
                        "repeat": False,
                    }
                )
            if not interior:
                singles.append((name, key, tuple(hide)))
        self.pairs = shot_image.toggle_pairs(singles)
        if self.pairs:
            # 노이즈 바닥: 첫 쌍의 덜 숨긴 시점을 같은 설정으로 한 장 더
            base = next(it for it in self.queue if it["name"] == self.pairs[0][1])
            repeat = dict(base)
            repeat.update(name=base["name"] + "_repeat", repeat=True)
            self.queue.append(repeat)
        # 같은 단계·같은 숨김끼리 모아 확장성·그룹 전환 횟수를 줄임(기본 단계, 숨김 없음 먼저)
        self.queue.sort(
            key=lambda it: (
                it["sg"] != self.base_level,
                it["sg"],
                len(it["hide"]),
                it["hide"],
                it["repeat"],
            )
        )
        self.planned = len(self.queue)

    def _set_scalability(self, level: int) -> None:
        # 무인 실행은 확장성 Low(GlobalIlluminationQuality 0 → Lumen GI 꺼짐, 천장이 검게 나옴)
        unreal.SystemLibrary.execute_console_command(self.world, f"scalability {level}")
        self.sg_now = level
        self.settle_since_change = 0

    def _restore_scalability(self) -> dict:
        restore_cvars(self.world, self.sg_saved)
        got = read_cvars(SG_CVARS)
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
                if self.queue[0]["hide"] != self.hidden_now:
                    self._apply_hide(self.queue[0]["hide"])
                    self.frames = (
                        WARMUP_FRAMES - SG_SETTLE_FRAMES
                    )  # 조명 상태가 크게 바뀜
                    return
                self._start_next()
                return
            checks = self._toggle_checks()
            shots = self.result["shots"].values()
            self.result["ok"] = (
                all(s.get("ok") for s in shots)
                and all(c["ok"] for c in checks.values())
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

    def _apply_hide(self, hide: tuple) -> dict:
        """hide 의 그룹만 숨기고 나머지 그룹은 켬. 그룹별 바뀐 액터 수"""
        changed = {
            g: uc.set_group_visible(self.paths.space_id, g, g not in hide)
            for g in uc.GROUPS
        }
        self.hidden_now = hide
        self.result.setdefault("group_toggles", []).append(
            {"hide": list(hide), "changed": changed}
        )
        return changed

    def _toggle_checks(self) -> dict:
        """숨김만 다른 사진 쌍의 평균 절대 차이 >= 기준"""
        shots = self.result["shots"]
        out = {}
        if not self.pairs:
            return out
        less = self.pairs[0][1]
        again = shots.get(less + "_repeat", {})
        if not (again.get("ok") and shots.get(less, {}).get("ok")):
            out["noise"] = {"ok": False, "why": "노이즈 바닥 사진 없음: " + less}
            self.result["toggle_checks"] = out
            return out
        noise = shot_image.mean_abs_diff(shots[less]["path"], again["path"])
        self.result["toggle_noise"] = {
            "pair": [less, less + "_repeat"],
            "diff": round(noise, 2),
        }
        for more, fewer, groups in self.pairs:
            a, b = shots.get(more, {}), shots.get(fewer, {})
            key = more + ">" + fewer
            if not (a.get("ok") and b.get("ok")):
                out[key] = {"ok": False, "why": "사진 없음"}
                continue
            diff = shot_image.mean_abs_diff(a["path"], b["path"])
            need = shot_image.toggle_min(groups, noise)
            out[key] = {
                "groups": list(groups),
                "diff": round(diff, 2),
                "min": round(need, 2),
                "ok": diff >= need,
            }
        self.result["toggle_checks"] = out
        return out

    def _start_next(self) -> None:
        it = self.queue.pop(0)
        it["hidden_actors"] = sum(
            len(uc.group_actors(self.paths.space_id, g)) for g in it["hide"]
        )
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
            "hidden_groups": list(it["hide"]),
            "hidden_actors": it["hidden_actors"],
            "frames_after_scalability_change": it["settle_frames"],
            "seconds": round(time.monotonic() - it["t0"], 1),
            "bytes": os.path.getsize(path) if ok else 0,
        }
        if ok and it["interior"]:
            luma = shot_image.band_luma(path, CEILING_BAND)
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
            if self.hidden_now:
                self._apply_hide(
                    ()
                )  # 저장하지 않지만 다음 코드가 숨긴 상태를 보지 않게 되돌림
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


GHOST_MOVE_M = 1.5  # 진단: 시점 쪽으로 옮기는 거리
GHOST_MOVE_TICKS = 45  # 그 거리를 나눠 옮기는 틱 수(매 틱 뷰포트 카메라 이동)
GHOST_SETTLE_FRAMES = 600  # 이동 전·멈춘 뒤 정지 프레임
GHOST_NOISE_FRAMES = 60  # 노이즈 바닥: 정지 사진 두 장 사이 프레임
GHOST_REALTIME_FRAMES = 300  # 실시간 확인: 천장 숨긴 직후와 이만큼 뒤 사진 비교
GHOST_REALTIME_MIN = (
    1.0  # 0~255, 이보다 작으면 프레임 사이 렌더 누적 없음으로 판정(가정)
)
GHOST_LOOKUP_PITCH = 60.0  # 올려다보기: 위로 이 각도(도), 바닥이 화면 밖
GHOST_ROTATE_YAW = 45.0  # 올려다본 채 좌우로 돌리는 각도(도)
GHOST_ROTATE_TICKS = 20  # 그 각도를 나눠 돌리는 틱 수
GHOST_SERIES_FRAMES = (
    0,
    5,
    15,
    30,
    60,
    120,
)  # 회전 멈춘 뒤 촬영 시점(프레임), 마지막은 정지 GHOST_SETTLE_FRAMES 뒤
GHOST_WALL_BAND = (0.3, 0.6)  # 정면 사진 벽 띠(세로 비율)
GHOST_LOOKUP_BAND = (0.2, 0.8)  # 올려다본 사진 천장 띠(세로 비율)
GHOST_VARIANTS = {
    "current": {},
    "lumen_temporal_off": {"r.Lumen.ScreenProbeGather.Temporal": 0},
    "fxaa": {"r.AntiAliasingMethod": 1},
    "taa": {"r.AntiAliasingMethod": 2},
    "screen_traces_off": {"r.Lumen.ScreenProbeGather.ScreenTraces": 0},
    "hwrt_on": {"r.Lumen.HardwareRayTracing": 1},
    "hwrt_off": {"r.Lumen.HardwareRayTracing": 0},
    # 성능 후보의 화질 비교용(run_space bench 의 spNN 판과 같은 값)
    "sp67": {"r.ScreenPercentage": 67},
    "sp75": {"r.ScreenPercentage": 75},
    "smrt_low": {
        "r.Shadow.Virtual.SMRT.RayCountLocal": 3,
        "r.Shadow.Virtual.SMRT.SamplesPerRayLocal": 4,
    },
}
GHOST_TIMEOUT_S = 3600.0


def ghost_variants() -> list[str]:
    """SPACE_GHOST_VARIANTS('current,fxaa', 기본 전부) → 비교 판 이름 목록"""
    text = os.environ.get("SPACE_GHOST_VARIANTS", "").strip()
    names = [v.strip() for v in text.split(",") if v.strip()] or list(GHOST_VARIANTS)
    unknown = sorted(set(names) - set(GHOST_VARIANTS))
    if unknown:
        raise ValueError(
            f"SPACE_GHOST_VARIANTS 읽기 실패: 모르는 판 {unknown}(허용 {list(GHOST_VARIANTS)})"
        )
    return names


def read_cvars(names) -> dict:
    """콘솔 변수 정수 값"""
    return {cv: unreal.SystemLibrary.get_console_variable_int_value(cv) for cv in names}


def restore_cvars(world, saved: dict) -> None:
    for cv, v in saved.items():
        unreal.SystemLibrary.execute_console_command(world, f"{cv} {v}")


class GhostRunner:
    """카메라 이동 잔상 진단(SPACE_CAPTURE_MODE=ghost, 결과 ghost.json 의 ghost_test).

    - 첫 실내 시점에서 뷰포트 카메라를 매 틱 옮기다 멈춘 직후 한 장, 정지 GHOST_SETTLE_FRAMES 뒤 한 장 → 평균 절대 차이(diff)
    - 노이즈 바닥(noise): 정지 사진 두 장(GHOST_NOISE_FRAMES 간격)의 차이
    - 올려다보기(바닥이 화면 밖): 천장 휘도 / 정면 사진 천장 띠 휘도 = lookup_ratio
    - 올려다본 채 좌우 회전 뒤 멈추고 GHOST_SERIES_FRAMES 마다 촬영 → 수렴 사진과의 차이 시계열, 90 % 수렴 프레임
    - 얼룩: 정면 천장·벽 띠, 올려다본 천장 띠의 shot_image.band_blotch. 판별 평균 프레임 시간(에디터 틱 간격, ms)
    - 끝에 실시간 확인: 천장을 숨긴 직후와 GHOST_REALTIME_FRAMES 뒤 사진이 같으면 프레임 사이 누적이 없어 재현 불가 표시
    - 비교 판의 콘솔 변수는 그 판 동안만 바꾸고 되돌림(프로젝트 설정 불변), 확장성도 시작 전 값으로 복원
    """

    def __init__(self):
        self.result = {"ok": False, "ghost_test": {}}
        self.model = uc.load_model()
        self.paths = uc.SpacePaths(self.model)
        self.out_dir = uc.build_dir() / "shots" / "ghost"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        for old in self.out_dir.glob("*.png"):
            old.unlink()
        self.variants = ghost_variants()
        self.start = time.monotonic()
        self.handle = None
        self.world = None
        self.li = None
        self.ues = None
        self.actors = {}
        self.steps = None
        self.wait_frames = 0
        self.task = None
        self.pose_a = self.pose_b = None
        self.sg_saved = {}
        self.cvar_saved = {}
        self.busy = False
        self.frame = 0
        self.dts = []

    def setup(self) -> None:
        uc.open_level(self.paths.map_path)
        self.ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        self.world = self.ues.get_editor_world()
        self.sg_saved = read_cvars(SG_CVARS)
        lis = [a for a in uc.all_actors() if type(a) is unreal.LevelInstance]
        if len(lis) != 1:
            raise RuntimeError(f"LI 액터 수 {len(lis)}")
        self.li = lis[0]
        views = [c for c in self.model.captures if c.kind == "view" and not c.open]
        if not views:
            raise RuntimeError("잔상 진단 실패: 실내 시점(view, open 아님) 없음")
        c = views[0]
        eye, at = unreal.Vector(*uc.to_ue(*c.eye)), unreal.Vector(*uc.to_ue(*c.at))
        rot = _aim(eye, at)
        dx, dy = at.x - eye.x, at.y - eye.y
        n = math.hypot(dx, dy) or 1.0
        move = GHOST_MOVE_M * 100.0
        self.pose_a = ((eye.x, eye.y, eye.z), rot)
        self.pose_b = ((eye.x + dx / n * move, eye.y + dy / n * move, eye.z), rot)
        self.result["ghost_test"].update(
            view=c.name,
            move_m=GHOST_MOVE_M,
            lookup_pitch=GHOST_LOOKUP_PITCH,
            rotate_yaw=GHOST_ROTATE_YAW,
            rotate_ticks=GHOST_ROTATE_TICKS,
            move_ticks=GHOST_MOVE_TICKS,
            settle_frames=GHOST_SETTLE_FRAMES,
            metric="두 장 RGB 평균 절대 차이(0~255, 4픽셀 표본)",
        )
        self.steps = self._script()

    def _set_view(self, xyz, rot) -> None:
        self.ues.set_level_viewport_camera_info(unreal.Vector(*xyz), rot)

    def _shot(self, name: str):
        """현재 뷰포트를 지연 없이 촬영(카메라 액터를 주지 않아 뷰포트 히스토리 유지)"""
        path = str(self.out_dir / f"{name}.png")
        if os.path.exists(path):
            os.remove(path)
        task = unreal.AutomationLibrary.take_high_res_screenshot(
            RES[0], RES[1], path, delay=0.0
        )
        if task is None or not task.is_valid_task():
            raise RuntimeError(f"스크린샷 작업 생성 실패: {name}")
        yield task
        if not (os.path.isfile(path) and os.path.getsize(path) > 0):
            raise RuntimeError(f"스크린샷 파일 없음: {path}")
        return path

    def _set_ceilings(self, visible: bool) -> None:
        uc.set_group_visible(self.paths.space_id, "ceiling", visible)

    def _script(self):
        gt = self.result["ghost_test"]
        unreal.SystemLibrary.execute_console_command(
            self.world, f"scalability {DEFAULT_SCALABILITY}"
        )
        self._set_view(*self.pose_a)
        yield GHOST_SETTLE_FRAMES
        table = gt.setdefault("variants", {})
        (ax, ay, az), rot = self.pose_a
        (bx, by, bz), _ = self.pose_b
        for name in self.variants:
            cvars = GHOST_VARIANTS[name]
            before = read_cvars(cvars)
            for cv, v in before.items():
                self.cvar_saved.setdefault(cv, v)
            for cv, v in cvars.items():
                unreal.SystemLibrary.execute_console_command(self.world, f"{cv} {v}")
            after = read_cvars(cvars)
            self._set_view(*self.pose_a)
            mark = len(self.dts)
            yield GHOST_SETTLE_FRAMES
            dts = self.dts[mark:]
            frame_ms = 1000.0 * sum(dts) / len(dts) if dts else None
            front = yield from self._shot(f"{name}_front")
            for i in range(1, GHOST_MOVE_TICKS + 1):
                t = i / GHOST_MOVE_TICKS
                xyz = (ax + (bx - ax) * t, ay + (by - ay) * t, az + (bz - az) * t)
                self._set_view(xyz, rot)
                yield 1
            moving = yield from self._shot(f"{name}_moving")
            yield GHOST_SETTLE_FRAMES
            still = yield from self._shot(f"{name}_still")
            yield GHOST_NOISE_FRAMES
            still2 = yield from self._shot(f"{name}_still2")
            look = yield from self._lookup(name, rot)
            restore_cvars(self.world, before)
            front_ceiling = shot_image.band_luma(front, CEILING_BAND)
            look["lookup_ratio"] = (
                round(look["lookup_luma"] / front_ceiling, 3) if front_ceiling else None
            )
            table[name] = {
                "frame_ms": round(frame_ms, 2) if frame_ms else None,
                "front_ceiling_luma": round(front_ceiling, 1),
                "blotch_front_ceiling": round(
                    shot_image.band_blotch(front, 0.0, CEILING_BAND), 2
                ),
                "blotch_front_wall": round(
                    shot_image.band_blotch(front, *GHOST_WALL_BAND), 2
                ),
                **look,
                "cvars": {
                    cv: {"before": before[cv], "want": v, "after": after[cv]}
                    for cv, v in cvars.items()
                },
                "applied": all(after[cv] == v for cv, v in cvars.items()),
                "diff": round(shot_image.mean_abs_diff(moving, still), 2),
                "noise": round(shot_image.mean_abs_diff(still, still2), 2),
            }
        # 실시간 확인(양성 대조): 큰 조명 변화 뒤 프레임이 쌓여 사진이 달라지는지.
        # 천장을 숨기면 햇빛이 든 Lumen 상태가 600 프레임 넘게 남아 다음 측정을 오염시키므로 맨 끝에 함
        self._set_view(*self.pose_a)
        self._set_ceilings(False)
        r0 = yield from self._shot("realtime_0")
        yield GHOST_REALTIME_FRAMES
        r1 = yield from self._shot("realtime_1")
        self._set_ceilings(True)
        rt = shot_image.mean_abs_diff(r0, r1)
        gt["realtime"] = {
            "diff": round(rt, 2),
            "min": GHOST_REALTIME_MIN,
            "ok": rt >= GHOST_REALTIME_MIN,
        }
        gt["reproducible"] = rt >= GHOST_REALTIME_MIN
        if not gt["reproducible"]:
            gt["why"] = (
                "프레임 사이 렌더 누적 없음(뷰포트 실시간 아님 또는 히스토리 초기화): "
                "무인 촬영으로 재현 불가, 비교 판 값은 믿을 수 없음"
            )

    def _lookup(self, name: str, rot):
        """올려다보기 수렴 사진 → 좌우 회전 → 멈춘 뒤 시계열 → 지표"""
        (ax, ay, az), _ = self.pose_a
        yaw0 = rot.yaw - GHOST_ROTATE_YAW / 2

        def look_rot(yaw: float):
            return unreal.Rotator(roll=0.0, pitch=GHOST_LOOKUP_PITCH, yaw=yaw)

        self._set_view((ax, ay, az), look_rot(yaw0))
        yield GHOST_SETTLE_FRAMES
        still = yield from self._shot(f"{name}_lookup")
        for i in range(1, GHOST_ROTATE_TICKS + 1):
            yaw = yaw0 + GHOST_ROTATE_YAW * i / GHOST_ROTATE_TICKS
            self._set_view((ax, ay, az), look_rot(yaw))
            yield 1
        stop = self.frame
        shots = []
        for f in GHOST_SERIES_FRAMES:
            wait = f - (self.frame - stop)
            if wait > 0:
                yield wait
            shots.append(
                (self.frame - stop, (yield from self._shot(f"{name}_rot_{f:03d}")))
            )
        yield GHOST_SETTLE_FRAMES
        final = yield from self._shot(f"{name}_rot_final")
        yield GHOST_NOISE_FRAMES
        final2 = yield from self._shot(f"{name}_rot_final2")
        floor = shot_image.mean_abs_diff(final, final2)
        series = [(f, round(shot_image.mean_abs_diff(p, final), 2)) for f, p in shots]
        return {
            "lookup_luma": round(shot_image.band_luma(still, 1.0), 1),
            "blotch_lookup": round(
                shot_image.band_blotch(still, *GHOST_LOOKUP_BAND), 2
            ),
            "rotate_series": series,
            "rotate_noise": round(floor, 2),
            "rotate_settle_90_frame": shot_image.settle_frame(series, floor),
        }

    def tick(self, dt: float) -> None:
        self.frame += 1
        self.dts.append(dt)
        if self.busy:
            return
        self.busy = True
        try:
            self._tick()
        finally:
            self.busy = False

    def _tick(self) -> None:
        try:
            if time.monotonic() - self.start > GHOST_TIMEOUT_S:
                raise TimeoutError(f"잔상 진단 {GHOST_TIMEOUT_S:.0f}s 초과")
            if not self.actors:
                if not self.li.is_loaded():
                    return
                by_label = {
                    a.get_actor_label(): a for a in uc.space_actors(self.paths.space_id)
                }
                if len(by_label) < len(self.model.placements):
                    return
                self.actors = by_label
                unreal.AutomationLibrary.finish_loading_before_screenshot()
                return
            if self.wait_frames > 0:
                self.wait_frames -= 1
                return
            if self.task is not None and not self.task.is_task_done():
                return
            self.task = None
            step = next(self.steps)
            if isinstance(step, int):
                self.wait_frames = step
            else:
                self.task = step
        except StopIteration:
            self.result["ok"] = True
            self._end()
        except Exception:  # noqa: BLE001 — 에디터 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
            self.result["error"] = traceback.format_exc()
            self._end()

    def _end(self) -> None:
        if self.handle is not None:
            unreal.unregister_slate_post_tick_callback(self.handle)
            self.handle = None
        self.result["seconds"] = round(time.monotonic() - self.start, 1)
        try:
            if self.world is not None:
                restore_cvars(self.world, self.cvar_saved)
                if self.sg_saved:
                    restore_cvars(self.world, self.sg_saved)
                    got = read_cvars(SG_CVARS)
                    self.result["scalability_restored"] = got == self.sg_saved
                    if got != self.sg_saved:
                        self.result["ok"] = False
        finally:
            try:
                uc.write_result("ghost", self.result)
            finally:
                unreal.EditorPythonScripting.set_keep_python_script_alive(False)
                uc.quit_editor()


MODES = {"shots": (ShotRunner, "capture"), "ghost": (GhostRunner, "ghost")}


_runner = None
_mode = os.environ.get("SPACE_CAPTURE_MODE", "shots")
_cls, _result_name = MODES.get(_mode, (None, "capture"))
try:
    if _cls is None:
        raise ValueError(
            f"SPACE_CAPTURE_MODE 읽기 실패: {_mode!r}(허용 {sorted(MODES)})"
        )
    # -ExecutePythonScript 는 스크립트가 끝나면 바로 에디터를 닫으므로 틱 콜백 동안 살려 둠
    unreal.EditorPythonScripting.set_keep_python_script_alive(True)
    _runner = _cls()
    _runner.setup()
    _runner.handle = unreal.register_slate_post_tick_callback(_runner.tick)
except Exception:  # noqa: BLE001 — 에디터 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
    if _runner is None:
        uc.write_result(_result_name, {"ok": False, "error": traceback.format_exc()})
        unreal.EditorPythonScripting.set_keep_python_script_alive(False)
        uc.quit_editor()
    else:
        _runner.result["error"] = traceback.format_exc()
        _runner._end()
