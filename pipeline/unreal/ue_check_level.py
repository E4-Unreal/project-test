"""dt-space 레벨 검사(에디터 Python).

1단계(LI 레벨을 직접 열고 동기): 배치 목록과 액터 1:1(라벨·메시·위치 1 mm·yaw·폴더·scale 1), 메시 경계·Nanite·충돌,
   YAML 주석·사용자 지시에서 옮긴 독립 기준(벽·개구부 범위, 문짝 경첩, N2 경첩 쪽, 바닥 y 방향), 트레이스
2단계(메인 맵, 틱 대기): LI 액터 1개·world_asset·로드됨·LI 안 DT 액터 수 = 배치 수, Packed Level Actor 에셋 여부
- 결과: <결과 폴더>/check.json. ok 는 failures 가 비었을 때만 true
"""

import os
import sys
import time
import traceback

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ue_common as dc

dy = dc.P
TOL_CM = 0.1  # 1 mm
TRACE_PROFILE = "Pawn"
LOAD_TIMEOUT_S = 120.0

# 원본 YAML 주석·사용자 지시 기준 경계(cm, 언리얼 y 반전). None 은 비교하지 않는 축
INDEPENDENT_BOUNDS = {
    "Wall_W1": (-10.0, -10.0, 0.0, 963.0, 10.0, 280.0),  # L자 양끝 연장 x −10~963
    "Floor_S1": (-10.0, -1005.0, -20.0, 963.0, 10.0, 0.0),  # 원본 y −0.1~10.05
    "Door_D1_Frame": (
        65.0,
        None,
        0.0,
        225.0,
        None,
        210.0,
    ),  # C1 동쪽 면 0.65 부터 폭 1.6
    "Window_N1_Frame": (None, -828.0, 113.0, None, -738.0, 276.0),  # y 7.38~8.28
    "Window_N2_Frame": (None, -600.0, 106.0, None, -410.0, 224.0),  # y 4.1~6.0
    "Window_N3_Frame": (186.0, None, 105.0, 381.0, None, 265.0),  # x 1.86~3.81
    "Window_N4_Frame": (584.0, None, 105.0, 779.0, None, 265.0),  # x 5.84~7.79
    "Window_N5_Frame": (245.5, None, 100.0, 906.5, None, 195.0),  # x 2.455~9.065
    "Ceiling_R02": (10.0, -699.0, 280.0, 955.0, -10.0, 280.0),
}
# 경첩 축(cm): 문짝은 문틀 안쪽 면(개구부 끝에서 50 mm 안쪽), N2 위 북쪽 칸은 북쪽 경첩(y 6.0 − 0.05)
INDEPENDENT_PIVOTS = {
    "Door_D1_LeafL": (70.0, -701.5, 0.0),
    "Door_D1_LeafR": (220.0, -701.5, 0.0),
    "Window_N2_Sash_10": (0.0, -595.0, 163.5),
}


def _traces():
    """(이름, 시작, 끝, 기대 라벨 또는 'clear')"""
    v = unreal.Vector
    return [
        ("floor_R01", v(480, -850, 250), v(480, -850, -50), "Floor_S1"),
        ("floor_R02", v(300, -354, 250), v(300, -354, -50), "Floor_S1"),
        (
            "door_D1_closed",
            v(90, -650, 100),
            v(90, -760, 100),
            "Door_D1_LeafL",
        ),  # 왼쪽 문짝(유리 x 112~130 피함)
        ("door_D2_closed", v(875, -950, 100), v(875, -1060, 100), "Door_D2_LeafL"),
        ("wall_W5", v(500, -650, 50), v(500, -760, 50), "Wall_W5"),
        (
            "window_N3_fixed",
            v(280, -60, 140),
            v(280, 60, 140),
            "Window_N3_Frame",
        ),  # 아래 고정 칸(105~170)
        (
            "window_N3_sliding",
            v(230, -60, 220),
            v(230, 60, 220),
            "Window_N3_Sash_10",
        ),  # 위 미닫이 서쪽 칸
        ("ceiling_R02", v(300, -354, 250), v(300, -354, 320), "Ceiling_R02"),
    ]


def _bounds(actor) -> list:
    origin, extent = actor.get_actor_bounds(False)
    return [
        origin.x - extent.x,
        origin.y - extent.y,
        origin.z - extent.z,
        origin.x + extent.x,
        origin.y + extent.y,
        origin.z + extent.z,
    ]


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


def check_li_level(model, result: dict, failures: list) -> None:
    dc.open_level(dc.LI_PATH)
    labels = dc.actors_by_label()
    expected = {p.label: p for p in model.placements}
    extra = sorted(
        lbl
        for lbl, acts in labels.items()
        if lbl not in expected
        and any(str(t).startswith(dc.ID_TAG) for a in acts for t in a.tags)
    )
    if extra:
        failures.append(f"배치 목록에 없는 DT 액터 {extra}")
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
            failures.append(
                f"{lbl} 위치 {[round(loc.x, 2), round(loc.y, 2), round(loc.z, 2)]} ≠ {list(p.location)}"
            )
        if p.kind != "rect_light" and abs(((rot.yaw - p.yaw) + 180) % 360 - 180) > 0.01:
            failures.append(f"{lbl} yaw {rot.yaw:.3f} ≠ {p.yaw}")
        if any(abs(s - 1.0) > 1e-6 for s in (scale.x, scale.y, scale.z)):
            failures.append(f"{lbl} scale {scale} ≠ 1")
        if str(a.get_folder_path()) != p.folder:
            failures.append(f"{lbl} 폴더 {a.get_folder_path()} ≠ {p.folder}")
        if p.mesh:
            mesh = a.static_mesh_component.static_mesh
            if mesh is None or mesh.get_name() != p.mesh:
                failures.append(
                    f"{lbl} 메시 {mesh.get_name() if mesh else None} ≠ {p.mesh}"
                )
    result["actors_matched"] = len(actors)

    # 메시: 경계(FBX 단위·축 변환), Nanite, 충돌
    mesh_info = {}
    for name, part in model.parts.items():
        mesh = unreal.EditorAssetLibrary.load_asset(f"{dc.MESH_DIR}/{name}")
        if mesh is None:
            failures.append(f"메시 없음 {name}")
            continue
        box = mesh.get_bounding_box()
        got = [box.min.x, box.min.y, box.min.z, box.max.x, box.max.y, box.max.z]
        exp = dy.ue_mesh_bounds(part)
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
        if nanite:
            failures.append(f"메시 {name} Nanite 켜짐")
        if part.collision != "none" and flag != want:
            failures.append(f"메시 {name} 충돌 {flag} ≠ {want}")
        mesh_info[name] = {
            "bounds": [round(v, 2) for v in got],
            "nanite": nanite,
            "trace_flag": str(flag),
        }
    result["meshes"] = mesh_info

    indep = {}
    for lbl, exp in INDEPENDENT_BOUNDS.items():
        if lbl not in actors:
            continue
        got = _bounds(actors[lbl])
        indep[lbl] = [round(v, 2) for v in got]
        if any(e is not None and abs(g - e) > TOL_CM for g, e in zip(got, exp)):
            failures.append(f"{lbl} 경계 {indep[lbl]} ≠ 기대 {list(exp)}")
    for lbl, exp in INDEPENDENT_PIVOTS.items():
        if lbl not in actors:
            continue
        loc = actors[lbl].get_actor_location()
        got = [loc.x, loc.y, loc.z]
        indep[f"{lbl}.pivot"] = [round(v, 2) for v in got]
        if any(abs(g - e) > TOL_CM for g, e in zip(got, exp)):
            failures.append(f"{lbl} 피벗 {indep[f'{lbl}.pivot']} ≠ 기대 {list(exp)}")
    # N2 옆열림 창짝은 북쪽 경첩에서 남쪽(언리얼 +y)으로 펼쳐짐: 경계 최소 y = 피벗 y
    if "Window_N2_Sash_10" in actors:
        b = _bounds(actors["Window_N2_Sash_10"])
        indep["Window_N2_Sash_10.min_y"] = round(b[1], 2)
        if abs(b[1] - (-595.0)) > 0.5 or b[4] <= -595.0:
            failures.append(
                f"N2 옆열림 창짝이 북쪽 경첩에서 남쪽으로 펼쳐지지 않음: y {b[1]:.1f}~{b[4]:.1f}"
            )
    result["independent"] = indep

    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    traces = {}
    for name, start, end, expect in _traces():
        got = _trace(world, start, end)
        traces[name] = {"expect": expect, "got": got}
        if got != expect:
            failures.append(f"트레이스 {name}: 기대 {expect}, 실제 {got}")
    result["traces"] = traces


class MainMapCheck:
    """메인 맵의 LI 로드는 틱이 돌아야 끝나므로 틱 콜백에서 확인"""

    def __init__(self, model, result, failures):
        self.model, self.result, self.failures = model, result, failures
        self.start = time.monotonic()
        self.handle = None

    def begin(self) -> None:
        dc.open_level(dc.MAP_PATH)
        self.lis = [a for a in dc.all_actors() if type(a) is unreal.LevelInstance]
        self.handle = unreal.register_slate_post_tick_callback(self.tick)

    def tick(self, _dt) -> None:
        try:
            loaded = bool(self.lis) and all(li.is_loaded() for li in self.lis)
            if not loaded and time.monotonic() - self.start < LOAD_TIMEOUT_S:
                return
            n_dt = len(dc.space_actors())
            if n_dt == 0 and loaded and time.monotonic() - self.start < LOAD_TIMEOUT_S:
                return  # 로드 직후 액터 등록 대기
            info = {
                "level_instances": len(self.lis),
                "loaded": loaded,
                "dt_actors_in_li": n_dt,
                "world_asset": self.lis[0].get_world_asset().get_path_name()
                if self.lis
                else None,
                "wait_s": round(time.monotonic() - self.start, 1),
            }
            if len(self.lis) != 1:
                self.failures.append(f"메인 맵 LI 액터 수 {len(self.lis)}(기대 1)")
            if not loaded:
                self.failures.append(f"LI 로드 안 됨({LOAD_TIMEOUT_S:.0f}s)")
            if info["world_asset"] and not info["world_asset"].startswith(dc.LI_PATH):
                self.failures.append(
                    f"LI world_asset {info['world_asset']} ≠ {dc.LI_PATH}"
                )
            if n_dt != len(self.model.placements):
                self.failures.append(
                    f"LI 안 DT 액터 {n_dt} ≠ 배치 {len(self.model.placements)}"
                )
            self.result["main_map"] = info
            self.result["packed_level_actor"] = {
                "asset_exists": unreal.EditorAssetLibrary.does_asset_exist(dc.PLA_PATH),
                "blocked": "FPackedLevelActorUtils(묶기)가 에디터 Python 에 노출되지 않음 — build.json 의 시험 결과 참고",
            }
            finish(self.result, self.failures, self)
        except Exception:  # noqa: BLE001 — 에디터·블렌더 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
            self.result["error"] = traceback.format_exc()
            finish(self.result, self.failures, self)


def finish(result, failures, runner=None) -> None:
    if runner is not None and runner.handle is not None:
        unreal.unregister_slate_post_tick_callback(runner.handle)
        runner.handle = None
    result["failures"] = failures
    result["ok"] = not failures and "error" not in result
    dc.write_result("check", result)
    unreal.EditorPythonScripting.set_keep_python_script_alive(False)
    dc.quit_editor()


_result, _failures = {"ok": False}, []
try:
    unreal.EditorPythonScripting.set_keep_python_script_alive(True)
    _model = dc.load_model()
    check_li_level(_model, _result, _failures)
    _runner = MainMapCheck(_model, _result, _failures)
    _runner.begin()
except Exception:  # noqa: BLE001 — 에디터·블렌더 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
    _result["error"] = traceback.format_exc()
    finish(_result, _failures)
