"""공간 레벨 검사(에디터 Python).

1단계(LI 레벨을 직접 열고 동기): 배치 목록과 액터 1:1(라벨·메시·위치 1 mm·yaw·폴더·scale 1), 메시 경계·Nanite·충돌,
   그룹 태그(Space.Group:) 1:1·그룹 액터 저장 visibility 참, 조명 Movable, 공용 마스터 재질 Nanite 사용 플래그, expect.yaml 의 독립 기준(액터 경계, 피벗, 옆열림 펼침 방위, 트레이스)
2단계(메인 맵, 틱 대기): LI 액터 1개·world_asset·로드됨·LI 안 공간 액터 수 = 배치 수, 해·하늘광 Movable
- 이 공간의 새 맵(/Game/Spaces/<AssetName>)만 열고 Space:<id> 태그로 세므로 다른 콘텐츠의 액터는 섞이지 않음
- 결과: SPACE_BUILD_DIR/results/check.json. ok 는 failures 가 비었을 때만 true
"""

import math
import os
import sys
import time
import traceback

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ue_common as uc

P = uc.P
MASTER = uc.MASTER_MATERIAL
TOL_CM = 0.1  # 1 mm
TRACE_PROFILE = "Pawn"
LOAD_TIMEOUT_S = 120.0
LI_SETTLE_FRAMES = 30  # LI 레벨을 연 뒤 메시 물리 상태가 생길 때까지 기다리는 틱
# 방위 → 언리얼 평면 단위 벡터(원본 y 반전)
UE_DIR = {
    "north": (0.0, -1.0),
    "south": (0.0, 1.0),
    "east": (1.0, 0.0),
    "west": (-1.0, 0.0),
}


def ue_bounds_from_m(spec: dict) -> list:
    """{x:[a,b], y:[a,b], z:[a,b]}(원본 m, null 허용) → 언리얼 [x0,y0,z0,x1,y1,z1](cm, None 허용)"""
    x, y, z = spec.get("x"), spec.get("y"), spec.get("z")
    lo = [
        x[0] * 100 if x else None,
        -y[1] * 100 if y else None,
        z[0] * 100 if z else None,
    ]
    hi = [
        x[1] * 100 if x else None,
        -y[0] * 100 if y else None,
        z[1] * 100 if z else None,
    ]
    return lo + hi


def actor_bounds(actor) -> list:
    origin, extent = actor.get_actor_bounds(False)
    return [
        origin.x - extent.x,
        origin.y - extent.y,
        origin.z - extent.z,
        origin.x + extent.x,
        origin.y + extent.y,
        origin.z + extent.z,
    ]


def spread_along(bounds: list, pivot: list, direction: tuple) -> tuple[float, float]:
    """피벗에서 방위 쪽·반대쪽으로 경계가 뻗은 거리(cm)"""
    dx, dy = direction
    ax = 0 if dx else 1
    sign = dx if dx else dy
    lo, hi = bounds[ax] - pivot[ax], bounds[ax + 3] - pivot[ax]
    return (hi, -lo) if sign > 0 else (-lo, hi)


def _trace(world, start, end):
    hit = unreal.SystemLibrary.line_trace_single_by_profile(
        world, start, end, TRACE_PROFILE, False, [], unreal.DrawDebugTrace.NONE, True
    )
    if hit is None:
        return "clear"
    t = hit.to_tuple()
    if not bool(t[0]):
        return "clear"
    actor = next((x for x in t if isinstance(x, unreal.Actor)), None)
    return actor.get_actor_label() if actor else "clear"


def check_actors(model, paths, failures: list) -> dict:
    labels = uc.actors_by_label()
    expected = {p.label: p for p in model.placements}
    extra = sorted(
        lbl
        for lbl, acts in labels.items()
        if lbl not in expected and any(uc.has_space_tag(a) for a in acts)
    )
    if extra:
        failures.append(f"배치 목록에 없는 공간 액터 {extra}")
    actors = {}
    for lbl, p in expected.items():
        acts = labels.get(lbl, [])
        if len(acts) != 1:
            failures.append(f"{lbl} 액터 수 {len(acts)}(기대 1)")
            continue
        a = actors[lbl] = acts[0]
        loc, rot, scale = (
            a.get_actor_location(),
            a.get_actor_rotation(),
            a.get_actor_scale3d(),
        )
        if any(abs(g - e) > TOL_CM for g, e in zip((loc.x, loc.y, loc.z), p.location)):
            got = [round(loc.x, 2), round(loc.y, 2), round(loc.z, 2)]
            failures.append(f"{lbl} 위치 {got} ≠ {list(p.location)}")
        if p.kind != "rect_light" and abs(((rot.yaw - p.yaw) + 180) % 360 - 180) > 0.01:
            failures.append(f"{lbl} yaw {rot.yaw:.3f} ≠ {p.yaw}")
        if any(abs(s - 1.0) > 1e-6 for s in (scale.x, scale.y, scale.z)):
            failures.append(f"{lbl} scale {scale} ≠ 1")
        if uc.actor_groups(a) != sorted(p.groups):
            failures.append(
                f"{lbl} 그룹 태그 {uc.actor_groups(a)} ≠ {sorted(p.groups)}"
            )
        if p.groups:
            # 저장된 LI 레벨에 숨긴 상태가 남지 않았는지(토글은 저장하지 않아야 함)
            hidden = [
                c.get_name() for c in uc.toggle_components(a) if not c.is_visible()
            ]
            if hidden:
                failures.append(f"{lbl} 저장된 컴포넌트 숨김 {hidden}")
        if str(a.get_folder_path()) != p.folder:
            failures.append(f"{lbl} 폴더 {a.get_folder_path()} ≠ {p.folder}")
        if p.kind == "rect_light":
            mob = a.rect_light_component.mobility
            if mob != unreal.ComponentMobility.MOVABLE:
                failures.append(f"{lbl} mobility {mob} ≠ Movable")
        if p.mesh:
            mesh = a.static_mesh_component.static_mesh
            if mesh is None or mesh.get_name() != p.mesh:
                failures.append(
                    f"{lbl} 메시 {mesh.get_name() if mesh else None} ≠ {p.mesh}"
                )
    for p in model.placements:
        if not p.attach_to or p.label not in actors or p.attach_to not in actors:
            continue
        child, parent = actors[p.label], actors[p.attach_to]
        got = child.get_attach_parent_actor()
        if got is None or got.get_actor_label() != p.attach_to:
            failures.append(
                f"{p.label} 부착 {got.get_actor_label() if got else None} ≠ {p.attach_to}"
            )
        cm = child.static_mesh_component.mobility
        pm = parent.static_mesh_component.mobility
        if cm != pm:
            failures.append(f"{p.label} mobility {cm} ≠ 본체 {pm}")
    return actors


def check_meshes(model, paths, failures: list) -> dict:
    info = {}
    for name, part in model.parts.items():
        mesh = unreal.EditorAssetLibrary.load_asset(f"{paths.mesh_dir}/{name}")
        if mesh is None:
            failures.append(f"메시 없음 {name}")
            continue
        box = mesh.get_bounding_box()
        got = [box.min.x, box.min.y, box.min.z, box.max.x, box.max.y, box.max.z]
        exp = P.ue_mesh_bounds(part)
        if any(abs(g - e) > TOL_CM for g, e in zip(got, exp)):
            failures.append(
                f"메시 {name} 경계 {[round(v, 2) for v in got]} ≠ {[round(v, 2) for v in exp]}"
            )
        nanite = mesh.get_editor_property("nanite_settings").get_editor_property(
            "enabled"
        )
        flag = mesh.get_editor_property("body_setup").get_editor_property(
            "collision_trace_flag"
        )
        want = (
            unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE
            if part.collision == "complex"
            else unreal.CollisionTraceFlag.CTF_USE_DEFAULT
        )
        if bool(nanite) != part.nanite:
            failures.append(f"메시 {name} Nanite {nanite} ≠ {part.nanite}")
        if part.collision != "none" and flag != want:
            failures.append(f"메시 {name} 충돌 {flag} ≠ {want}")
        info[name] = {
            "bounds": [round(v, 2) for v in got],
            "nanite": bool(nanite),
            "trace_flag": str(flag),
        }
    return info


def check_master_material(failures: list) -> dict:
    """공용 마스터 재질(이 프로세스에서 디스크로부터 읽은 값)의 Nanite 사용 플래그"""
    path = f"{uc.SHARED_MAT_DIR}/{MASTER}"
    master = unreal.EditorAssetLibrary.load_asset(path)
    if master is None:
        failures.append(f"마스터 재질 없음 {path}")
        return {}
    used = bool(master.get_editor_property("used_with_nanite"))
    if not used:
        failures.append(f"{path} used_with_nanite 거짓")
    return {"path": path, "used_with_nanite": used}


ENV_LIGHTS = ("Sun", "SkyLight")


def check_env_lights(failures: list) -> dict:
    """메인 맵 해·하늘광 mobility(Lumen 동적 조명)"""
    out = {}
    by_label = uc.actors_by_label()
    for lbl in ENV_LIGHTS:
        acts = by_label.get(lbl, [])
        if len(acts) != 1:
            failures.append(f"메인 맵 {lbl} 액터 수 {len(acts)}(기대 1)")
            continue
        mob = acts[0].light_component.mobility
        out[lbl] = str(mob)
        if mob != unreal.ComponentMobility.MOVABLE:
            failures.append(f"{lbl} mobility {mob} ≠ Movable")
    return out


RENDER_CVARS = {
    # Lumen 하드웨어 레이 트레이싱 끔: 켜면 올려다본 천장 가운데 어두운 사각 얼룩·회전 잔상(ghost 진단으로 확인)
    "r.Lumen.HardwareRayTracing": 0,
    # 내부 해상도 50 %·모션 블러 끔(2026-11-28 bench 결정, [SystemSettings])
    "r.ScreenPercentage": 50.0,
    "r.MotionBlurQuality": 0,
}


def check_render_cvars(failures: list) -> dict:
    """프로젝트 렌더 설정(DefaultEngine.ini) 적용 값. 기대값이 float 면 float cvar 로 읽는다"""
    out = {}
    for cv, want in RENDER_CVARS.items():
        if isinstance(want, float):
            got = unreal.SystemLibrary.get_console_variable_float_value(cv)
        else:
            got = unreal.SystemLibrary.get_console_variable_int_value(cv)
        out[cv] = got
        if not math.isclose(got, want, abs_tol=1e-3):
            failures.append(f"렌더 설정 {cv}={got} ≠ {want}(DefaultEngine.ini)")
    return out


def check_independent(expect: dict, actors: dict, failures: list) -> dict:
    out = {}
    for lbl, spec in (expect.get("actor_bounds_m") or {}).items():
        if lbl not in actors:
            failures.append(f"독립 기준 액터 없음 {lbl}")
            continue
        exp = ue_bounds_from_m(spec)
        got = actor_bounds(actors[lbl])
        out[lbl] = [round(v, 2) for v in got]
        if any(e is not None and abs(g - e) > TOL_CM for g, e in zip(got, exp)):
            failures.append(f"{lbl} 경계 {out[lbl]} ≠ 기대 {exp}")
    for lbl, src in (expect.get("pivots_m") or {}).items():
        if lbl not in actors:
            failures.append(f"독립 기준 액터 없음 {lbl}")
            continue
        exp = uc.to_ue(*src)
        loc = actors[lbl].get_actor_location()
        got = [loc.x, loc.y, loc.z]
        out[f"{lbl}.pivot"] = [round(v, 2) for v in got]
        if any(abs(g - e) > TOL_CM for g, e in zip(got, exp)):
            failures.append(f"{lbl} 피벗 {out[f'{lbl}.pivot']} ≠ 기대 {list(exp)}")
    for lbl, side in (expect.get("side_hung_spread") or {}).items():
        a = actors.get(lbl)
        if a is None:
            failures.append(f"독립 기준 액터 없음 {lbl}")
            continue
        loc = a.get_actor_location()
        fwd, back = spread_along(actor_bounds(a), [loc.x, loc.y, loc.z], UE_DIR[side])
        out[f"{lbl}.spread_{side}_cm"] = [round(fwd, 1), round(back, 1)]
        if fwd < 10.0 or back > 0.5:
            failures.append(
                f"{lbl} 창짝이 경첩에서 {side} 로 펼쳐지지 않음: 앞 {fwd:.1f} cm, 뒤 {back:.1f} cm"
            )
    return out


def check_traces(expect: dict, failures: list) -> dict:
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    out = {}
    for t in expect.get("traces_m") or []:
        start, end = (
            unreal.Vector(*uc.to_ue(*t["start"])),
            unreal.Vector(*uc.to_ue(*t["end"])),
        )
        got = _trace(world, start, end)
        out[t["name"]] = {"expect": t["expect"], "got": got}
        if got != t["expect"]:
            failures.append(f"트레이스 {t['name']}: 기대 {t['expect']}, 실제 {got}")
    return out


def check_camera_clearance(model, failures: list) -> dict:
    """촬영 시점 눈에서 6 방향(±x ±y ±z)으로 여유 반경만큼 트레이스해 맞는 게 없어야 함
    (spacekit/camera.py 순수 검사와 독립: 실제 충돌 형상 기준)"""
    from spacekit.camera import VIEW_CAMERA

    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    r = VIEW_CAMERA.radius * 100.0
    out = {}
    for c in model.captures:
        if c.kind != "view":
            continue
        eye = unreal.Vector(*uc.to_ue(*c.eye))
        hits = {}
        for name, (dx, dy, dz) in (
            ("+x", (r, 0, 0)),
            ("-x", (-r, 0, 0)),
            ("+y", (0, r, 0)),
            ("-y", (0, -r, 0)),
            ("+z", (0, 0, r)),
            ("-z", (0, 0, -r)),
        ):
            got = _trace(world, eye, unreal.Vector(eye.x + dx, eye.y + dy, eye.z + dz))
            if got != "clear":
                hits[name] = got
        out[c.name] = hits or "clear"
        if hits:
            failures.append(f"카메라 {c.name} 여유 {r:.0f} cm 안에 {hits}")
    return out


DOOR_MIN_SPREAD_CM = 50.0  # 연 문짝이 경첩에서 기대 방위로 뻗어야 하는 최소 거리
DOOR_MAX_BACK_CM = 3.0
SASH_MIN_PUSH_CM = 5.0  # 연 위걸이 창짝이 바깥쪽으로 더 나가야 하는 최소 거리


def check_open_directions(model, expect: dict, actors: dict, failures: list) -> dict:
    """문짝·위걸이 창짝을 실제로 열어(저장 안 함) 경계가 기대 방위로 나가는지, 확인 뒤 되돌림"""
    out = {}
    for oid, side in (expect.get("open_side") or {}).items():
        for p in model.placements:
            if p.kind != "door_leaf" or p.ident != oid:
                continue
            a = actors.get(p.label)
            if a is None:
                failures.append(f"열림 검사 액터 없음 {p.label}")
                continue
            loc = a.get_actor_location()
            pivot = [loc.x, loc.y, loc.z]
            uc.apply_pose(a, p.open, 1.0)
            fwd, back = spread_along(actor_bounds(a), pivot, UE_DIR[side])
            uc.apply_pose(a, p.open, -1.0)
            out[f"{p.label}.open_{side}_cm"] = [round(fwd, 1), round(back, 1)]
            if fwd < DOOR_MIN_SPREAD_CM or back > DOOR_MAX_BACK_CM:
                failures.append(
                    f"{p.label} 열림 방향이 {side} 아님: 앞 {fwd:.1f} cm, 뒤 {back:.1f} cm"
                )
    for oid, side in (expect.get("window_out_side") or {}).items():
        for p in model.placements:
            if p.kind != "window_sash" or p.ident != oid or not p.open.roll:
                continue
            a = actors.get(p.label)
            if a is None:
                failures.append(f"열림 검사 액터 없음 {p.label}")
                continue
            loc = a.get_actor_location()
            pivot = [loc.x, loc.y, loc.z]
            before, _ = spread_along(actor_bounds(a), pivot, UE_DIR[side])
            uc.apply_pose(a, p.open, 1.0)
            after, _ = spread_along(actor_bounds(a), pivot, UE_DIR[side])
            uc.apply_pose(a, p.open, -1.0)
            out[f"{p.label}.out_{side}_cm"] = round(after - before, 1)
            if after - before < SASH_MIN_PUSH_CM:
                failures.append(
                    f"{p.label} 아래 가장자리가 {side} 로 나가지 않음: {after - before:.1f} cm"
                )
    return out


def check_default_maps(paths, failures: list) -> dict:
    """DefaultEngine.ini 의 GameDefaultMap·EditorStartupMap 이 있는 맵인지(이 공간 맵이면 메인 맵 검사로 열림 확인)"""
    ini = os.path.join(unreal.Paths.project_config_dir(), "DefaultEngine.ini")
    out = {}
    with open(ini, encoding="utf-8-sig") as f:
        for line in f:
            key, _, value = line.strip().partition("=")
            if key in ("GameDefaultMap", "EditorStartupMap"):
                pkg = value.split(".")[0]
                exists = unreal.EditorAssetLibrary.does_asset_exist(pkg)
                out[key] = {
                    "map": pkg,
                    "exists": exists,
                    "this_space": pkg == paths.map_path,
                }
                if not exists:
                    failures.append(
                        f"{key} {pkg} 맵 없음(Test/Config/DefaultEngine.ini)"
                    )
    return out


def check_li_level(model, paths, expect: dict, result: dict, failures: list) -> None:
    """LI 레벨 검사(레벨을 연 뒤 몇 틱 지나 메시 물리 상태가 생긴 다음 호출)"""
    actors = check_actors(model, paths, failures)
    result["actors_matched"] = len(actors)
    result["meshes"] = check_meshes(model, paths, failures)
    result["master_material"] = check_master_material(failures)
    result["independent"] = check_independent(expect, actors, failures)
    result["traces"] = check_traces(expect, failures)
    result["camera_clearance"] = check_camera_clearance(model, failures)


class CheckRunner:
    """틱 콜백 단계: LI 레벨 열기 → 틱 대기 → LI 검사 → 메인 맵 열기 → LI 로드 대기 → 메인 맵 검사.

    - 새로 임포트한 메시는 비동기 빌드가 끝나는 첫 틱 전까지 물리 상태가 없어 트레이스가 모두 빗나감
      (같은 경로에 예전 캐시가 있으면 우연히 맞으므로 동기 검사는 쓰지 않음)
    """

    def __init__(self, model, paths, expect, result, failures):
        self.model, self.paths, self.expect = model, paths, expect
        self.result, self.failures = result, failures
        self.phase = "li"
        self.frames = 0
        self.start = time.monotonic()
        self.handle = None
        self.lis = []

    def begin(self) -> None:
        uc.open_level(self.paths.li_path)
        self.handle = unreal.register_slate_post_tick_callback(self.tick)

    def tick(self, _dt) -> None:
        try:
            self.frames += 1
            if self.phase == "li":
                if self.frames < LI_SETTLE_FRAMES:
                    return
                check_li_level(
                    self.model, self.paths, self.expect, self.result, self.failures
                )
                uc.open_level(self.paths.map_path)
                self.lis = [
                    a for a in uc.all_actors() if type(a) is unreal.LevelInstance
                ]
                self.phase, self.start = "main", time.monotonic()
                return
            self._check_main_map()
        except Exception:  # noqa: BLE001 — 에디터 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
            self.result["error"] = traceback.format_exc()
            finish(self.result, self.failures, self)

    def _check_main_map(self) -> None:
        waited = time.monotonic() - self.start
        loaded = bool(self.lis) and all(li.is_loaded() for li in self.lis)
        if not loaded and waited < LOAD_TIMEOUT_S:
            return
        n_space = len(uc.space_actors(self.paths.space_id))
        if n_space == 0 and loaded and waited < LOAD_TIMEOUT_S:
            return  # 로드 직후 액터 등록 대기
        world_asset = (
            self.lis[0].get_world_asset().get_path_name() if self.lis else None
        )
        self.result["main_map"] = {
            "level_instances": len(self.lis),
            "loaded": loaded,
            "space_actors_in_li": n_space,
            "world_asset": world_asset,
            "wait_s": round(waited, 1),
        }
        if len(self.lis) != 1:
            self.failures.append(f"메인 맵 LI 액터 수 {len(self.lis)}(기대 1)")
        if not loaded:
            self.failures.append(f"LI 로드 안 됨({LOAD_TIMEOUT_S:.0f}s)")
        if world_asset and not world_asset.startswith(self.paths.li_path):
            self.failures.append(f"LI world_asset {world_asset} ≠ {self.paths.li_path}")
        if n_space != len(self.model.placements):
            self.failures.append(
                f"LI 안 공간 액터 {n_space} ≠ 배치 {len(self.model.placements)}"
            )
        self.result["default_maps"] = check_default_maps(self.paths, self.failures)
        self.result["env_lights"] = check_env_lights(self.failures)
        self.result["render_cvars"] = check_render_cvars(self.failures)
        # 열림 방향은 로드된 LI 액터를 움직여 보고 저장하지 않음(LI 레벨을 더럽히지 않게 메인 맵에서)
        actors = {a.get_actor_label(): a for a in uc.space_actors(self.paths.space_id)}
        self.result["open_directions"] = check_open_directions(
            self.model, self.expect, actors, self.failures
        )
        finish(self.result, self.failures, self)


def finish(result, failures, runner=None) -> None:
    if runner is not None and runner.handle is not None:
        unreal.unregister_slate_post_tick_callback(runner.handle)
        runner.handle = None
    result["failures"] = failures
    result["ok"] = not failures and "error" not in result
    try:
        uc.write_result("check", result)
    finally:
        unreal.EditorPythonScripting.set_keep_python_script_alive(False)
        uc.quit_editor()


_result, _failures = {"ok": False}, []
try:
    unreal.EditorPythonScripting.set_keep_python_script_alive(True)
    _model = uc.load_model()
    _runner = CheckRunner(
        _model, uc.SpacePaths(_model), uc.load_expect(), _result, _failures
    )
    _runner.begin()
except Exception:  # noqa: BLE001 — 에디터 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
    _result["error"] = traceback.format_exc()
    finish(_result, _failures)
