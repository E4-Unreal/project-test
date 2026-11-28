"""공간 레벨 검사(에디터 Python). 레벨 셋을 차례로 연다(각각 틱을 기다려 물리 상태가 생긴 뒤).

1. 건물 원본 LI_<Asset>_Building: packed 배치와 액터 1:1(라벨·메시·위치 1 mm·yaw·폴더·scale 1), 메시 경계·Nanite·충돌,
   공용 마스터 재질 Nanite 플래그, expect.yaml 독립 기준 중 이 레벨에 있는 것(Wall_W1·Floor_S1·Window_N5_Frame 경계)
2. 공간 LI_<Asset>_Space: PLA ISM 인스턴스 수 = packed 수, 문·창 BP 수·클래스·계약 구현체(find_opening)·자리,
   BP 부품(<Door|Window>_<ID>_<컴포넌트>) 위치·yaw·메시·mobility, loose 액터 1:1·그룹 태그·부착, 나머지 독립 기준
   (문틀·창틀·천장 경계, 피벗, 옆열림 펼침), 트레이스(맞은 컴포넌트로 라벨: PLA 는 인스턴스 위치로 배치 찾기), 카메라 여유
3. 메인 맵 L_<Asset>: LI 1개·world_asset·로드됨·공간 액터 수 = PLA 1 + 문창 BP + loose, 기본 맵, 해·하늘광 Movable,
   렌더 설정, 열림 방향(계약으로 열고 닫음, 저장 안 함)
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
import lb_unreal as uc

P = uc.P
MASTER = uc.MASTER_MATERIAL
TOL_CM = 0.1  # 1 mm
TRACE_PROFILE = "Pawn"
LOAD_TIMEOUT_S = 120.0
SETTLE_FRAMES = 30  # 레벨을 연 뒤 메시 물리 상태가 생길 때까지 기다리는 틱
PACKED_MATCH_CM = 1.0  # 트레이스가 맞은 ISM 인스턴스와 배치 위치 허용 오차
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


def spread_along(bounds: list, pivot: list, direction: tuple) -> tuple[float, float]:
    """피벗에서 방위 쪽·반대쪽으로 경계가 뻗은 거리(cm)"""
    dx, dy = direction
    ax = 0 if dx else 1
    sign = dx if dx else dy
    lo, hi = bounds[ax] - pivot[ax], bounds[ax + 3] - pivot[ax]
    return (hi, -lo) if sign > 0 else (-lo, hi)


def _yaw_diff(a: float, b: float) -> float:
    return abs(((a - b) + 180) % 360 - 180)


def _vec(v) -> list:
    return [v.x, v.y, v.z]


def _editor_world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


class PackedIndex:
    """packed 배치를 메시 이름별로 모아, 맞은 ISM 인스턴스 위치로 원래 라벨을 찾는다(순서에 기대지 않음)"""

    def __init__(self, model) -> None:
        self.by_mesh = {}
        for p in model.placements:
            if p.bundle == "packed":
                self.by_mesh.setdefault(p.mesh, []).append(p)

    def label(self, comp, item: int) -> str | None:
        mesh = comp.static_mesh.get_name() if comp.static_mesh else None
        got = comp.get_instance_transform(item, True)
        xf = got[-1] if isinstance(got, tuple) else got
        if xf is None:
            return None
        loc = xf.translation
        for p in self.by_mesh.get(mesh, []):
            if math.dist((loc.x, loc.y, loc.z), p.location) < PACKED_MATCH_CM:
                return p.label
        return None


def _hit_label(hit, packed: PackedIndex | None) -> str:
    """트레이스 결과 → 라벨: 문·창 BP 는 <Door|Window>_<ID>_<컴포넌트>, PLA 는 인스턴스 위치로 찾은 배치 라벨, 그 밖은 액터 라벨"""
    t = hit.to_tuple()
    if not bool(t[0]):
        return "clear"
    actor = next((x for x in t if isinstance(x, unreal.Actor)), None)
    comp = next((x for x in t if isinstance(x, unreal.PrimitiveComponent)), None)
    if actor is None:
        return "clear"
    kind = uc.actor_tag(actor, uc.KIND_TAG)
    if kind in uc.OPENING_KINDS and comp is not None:
        return f"{uc.OPENING_KINDS[kind]}_{uc.actor_tag(actor, uc.ELEM_TAG)}_{comp.get_name()}"
    if isinstance(comp, unreal.InstancedStaticMeshComponent) and packed is not None:
        item = t[13] if len(t) > 13 and isinstance(t[13], int) else -1
        return packed.label(comp, item) or f"{actor.get_actor_label()}#{item}"
    return actor.get_actor_label()


def _trace(world, start, end, packed: PackedIndex | None = None) -> str:
    hit = unreal.SystemLibrary.line_trace_single_by_profile(
        world, start, end, TRACE_PROFILE, False, [], unreal.DrawDebugTrace.NONE, True
    )
    return "clear" if hit is None else _hit_label(hit, packed)


def check_actors(placements: list, failures: list, attach: bool) -> dict:
    """배치 목록과 지금 레벨의 액터 1:1(라벨·위치·yaw·scale·그룹·폴더·메시·mobility). 라벨 → 액터"""
    labels = uc.actors_by_label()
    expected = {p.label: p for p in placements}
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
        if any(abs(g - e) > TOL_CM for g, e in zip(_vec(loc), p.location)):
            got = [round(v, 2) for v in _vec(loc)]
            failures.append(f"{lbl} 위치 {got} ≠ {list(p.location)}")
        if p.kind != "rect_light" and _yaw_diff(rot.yaw, p.yaw) > 0.01:
            failures.append(f"{lbl} yaw {rot.yaw:.3f} ≠ {p.yaw}")
        if any(abs(s - 1.0) > 1e-6 for s in (scale.x, scale.y, scale.z)):
            failures.append(f"{lbl} scale {scale} ≠ 1")
        if uc.actor_groups(a) != sorted(p.groups):
            failures.append(
                f"{lbl} 그룹 태그 {uc.actor_groups(a)} ≠ {sorted(p.groups)}"
            )
        if p.groups:
            # 저장된 레벨에 숨긴 상태가 남지 않았는지(토글은 저장하지 않아야 함)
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
    if attach:
        for p in placements:
            if not p.attach_to or p.label not in actors or p.attach_to not in actors:
                continue
            got = actors[p.label].get_attach_parent_actor()
            if got is None or got.get_actor_label() != p.attach_to:
                failures.append(
                    f"{p.label} 부착 {got.get_actor_label() if got else None} ≠ {p.attach_to}"
                )
    return actors


def check_extra_actors(expected_labels: set, failures: list, where: str) -> None:
    """공간 태그가 붙었는데 기대 목록에 없는 액터"""
    extra = sorted(
        lbl
        for lbl, acts in uc.actors_by_label().items()
        if lbl not in expected_labels and any(uc.has_space_tag(a) for a in acts)
    )
    if extra:
        failures.append(f"{where}: 기대 목록에 없는 공간 액터 {extra}")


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


def check_independent(expect: dict, views: dict, done: set, failures: list) -> dict:
    """expect.yaml 독립 기준 중 views(라벨 → PartView)에 있는 것만 본다. 본 항목은 done 에 더한다"""
    out = {}
    for lbl, spec in (expect.get("actor_bounds_m") or {}).items():
        if lbl not in views:
            continue
        exp = ue_bounds_from_m(spec)
        got = views[lbl].bounds()
        out[lbl] = [round(v, 2) for v in got]
        done.add(f"bounds:{lbl}")
        if any(e is not None and abs(g - e) > TOL_CM for g, e in zip(got, exp)):
            failures.append(f"{lbl} 경계 {out[lbl]} ≠ 기대 {exp}")
    for lbl, src in (expect.get("pivots_m") or {}).items():
        if lbl not in views:
            continue
        exp = uc.to_ue(*src)
        got = _vec(views[lbl].location)
        out[f"{lbl}.pivot"] = [round(v, 2) for v in got]
        done.add(f"pivot:{lbl}")
        if any(abs(g - e) > TOL_CM for g, e in zip(got, exp)):
            failures.append(f"{lbl} 피벗 {out[f'{lbl}.pivot']} ≠ 기대 {list(exp)}")
    for lbl, side in (expect.get("side_hung_spread") or {}).items():
        if lbl not in views:
            continue
        v = views[lbl]
        fwd, back = spread_along(v.bounds(), _vec(v.location), UE_DIR[side])
        out[f"{lbl}.spread_{side}_cm"] = [round(fwd, 1), round(back, 1)]
        done.add(f"spread:{lbl}")
        if fwd < 10.0 or back > 0.5:
            failures.append(
                f"{lbl} 창짝이 경첩에서 {side} 로 펼쳐지지 않음: 앞 {fwd:.1f} cm, 뒤 {back:.1f} cm"
            )
    return out


def check_independent_done(expect: dict, done: set, failures: list) -> None:
    """독립 기준 항목이 어느 레벨에서도 확인되지 않았으면 실패"""
    want = (
        {f"bounds:{k}" for k in expect.get("actor_bounds_m") or {}}
        | {f"pivot:{k}" for k in expect.get("pivots_m") or {}}
        | {f"spread:{k}" for k in expect.get("side_hung_spread") or {}}
    )
    missing = sorted(want - done)
    if missing:
        failures.append(f"독립 기준 대상 없음 {missing}")


def check_traces(expect: dict, packed: PackedIndex, failures: list) -> dict:
    world = _editor_world()
    out = {}
    for t in expect.get("traces_m") or []:
        start = unreal.Vector(*uc.to_ue(*t["start"]))
        end = unreal.Vector(*uc.to_ue(*t["end"]))
        got = _trace(world, start, end, packed)
        out[t["name"]] = {"expect": t["expect"], "got": got}
        if got != t["expect"]:
            failures.append(f"트레이스 {t['name']}: 기대 {t['expect']}, 실제 {got}")
    return out


def check_camera_clearance(model, failures: list) -> dict:
    """촬영 시점 눈에서 6 방향(±x ±y ±z)으로 여유 반경만큼 트레이스해 맞는 게 없어야 함
    (lb_plan/camera.py 순수 검사와 독립: 실제 충돌 형상 기준)"""
    from lb_plan.camera import VIEW_CAMERA

    world = _editor_world()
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


def check_packed(model, failures: list) -> dict:
    """공간 레벨의 PLA: 태그 Space.Kind:building 액터 1개, ISM 인스턴스 총수 = packed 배치 수"""
    want = sum(1 for p in model.placements if p.bundle == "packed")
    buildings = [
        a
        for a in uc.space_actors(model.config.space_id)
        if uc.actor_tag(a, uc.KIND_TAG) == "building"
    ]
    if len(buildings) != 1:
        failures.append(f"PLA 액터 수 {len(buildings)}(기대 1)")
        return {"actors": len(buildings)}
    comps = buildings[0].get_components_by_class(unreal.InstancedStaticMeshComponent)
    got = sum(c.get_instance_count() for c in comps)
    if got != want:
        failures.append(f"PLA 인스턴스 {got} ≠ packed 배치 {want}")
    return {
        "label": buildings[0].get_actor_label(),
        "class": buildings[0].get_class().get_name(),
        "ism_components": len(comps),
        "instances": got,
    }


def check_openings(model, failures: list) -> dict:
    """문·창 BP: 개구부마다 1개, 클래스(공유 BP 이름)·부모·계약 구현체·자리·폴더"""
    by_id = uc.opening_actors(model.config.space_id)
    if sorted(by_id) != sorted(model.units):
        failures.append(f"문·창 BP {sorted(by_id)} ≠ 개구부 단위 {sorted(model.units)}")
    lib = unreal.LevelBuilderRuntimeLibrary
    out = {}
    for oid, u in model.units.items():
        a = by_id.get(oid)
        if a is None:
            continue
        cls = a.get_class()
        # Python 은 BP 인스턴스를 가장 가까운 C++ 클래스 타입으로 감싼다: 그 이름이 네이티브 부모
        # (Blueprint.parent_class 는 Python 에 노출되지 않음)
        parent = type(a).__name__
        impl = lib.find_opening(a)
        loc, rot = a.get_actor_location(), a.get_actor_rotation()
        out[oid] = {
            "class": cls.get_name(),
            "implementer": impl.get_class().get_name() if impl else None,
            "label": a.get_actor_label(),
            "parent": parent,
        }
        if cls.get_name() != f"{u.blueprint}_C":
            failures.append(f"{oid} BP 클래스 {cls.get_name()} ≠ {u.blueprint}_C")
        want_parent = u.parent_class.rsplit(".", 1)[-1] if u.parent_class else "Actor"
        if parent != want_parent:
            failures.append(f"{oid} BP 부모 {parent} ≠ {want_parent}")
        if impl is None:
            failures.append(f"{oid} 계약 구현체 없음(find_opening)")
        if any(abs(g - e) > TOL_CM for g, e in zip(_vec(loc), u.location)):
            failures.append(
                f"{oid} BP 위치 {[round(v, 2) for v in _vec(loc)]} ≠ {list(u.location)}"
            )
        if _yaw_diff(rot.yaw, u.yaw) > 0.01:
            failures.append(f"{oid} BP yaw {rot.yaw:.3f} ≠ {u.yaw}")
        if str(a.get_folder_path()) != u.folder:
            failures.append(f"{oid} BP 폴더 {a.get_folder_path()} ≠ {u.folder}")
    return out


def check_unit_parts(model, views: dict, failures: list) -> int:
    """BP 부품 컴포넌트(라벨 <Door|Window>_<ID>_<컴포넌트>) 위치·yaw·메시·mobility = 원래 배치"""
    by_label = {p.label: p for p in model.placements}
    n = 0
    for u in model.units.values():
        for x in u.parts:
            v = views.get(x.label)
            if v is None:
                failures.append(f"BP 부품 없음 {x.label}")
                continue
            p = by_label[x.label]
            n += 1
            got = _vec(v.location)
            if any(abs(g - e) > TOL_CM for g, e in zip(got, p.location)):
                failures.append(
                    f"{x.label} 위치 {[round(q, 2) for q in got]} ≠ {list(p.location)}"
                )
            if _yaw_diff(v.rotation.yaw, p.yaw) > 0.01:
                failures.append(f"{x.label} yaw {v.rotation.yaw:.3f} ≠ {p.yaw}")
            mesh = v.mesh
            if mesh is None or mesh.get_name() != p.mesh:
                failures.append(
                    f"{x.label} 메시 {mesh.get_name() if mesh else None} ≠ {p.mesh}"
                )
            want = (
                unreal.ComponentMobility.MOVABLE
                if x.movable
                else unreal.ComponentMobility.STATIC
            )
            if v.mobility != want:
                failures.append(f"{x.label} mobility {v.mobility} ≠ {want}")
    return n


DOOR_MIN_SPREAD_CM = 50.0  # 연 문짝이 경첩에서 기대 방위로 뻗어야 하는 최소 거리
DOOR_MAX_BACK_CM = 3.0
SASH_MIN_PUSH_CM = 5.0  # 연 위걸이 창짝이 바깥쪽으로 더 나가야 하는 최소 거리


def check_open_directions(model, expect: dict, failures: list) -> dict:
    """문·창 BP 를 계약으로 열어(저장 안 함) 문짝·위걸이 창짝 경계가 기대 방위로 나가는지, 확인 뒤 닫음"""
    space = model.config.space_id
    by_id = uc.opening_actors(space)
    out = {}

    def measure(oid, kinds, side, roll_only):
        a = by_id.get(oid)
        if a is None:
            failures.append(f"열림 검사 BP 없음 {oid}")
            return
        views = uc.space_parts(space)
        targets = [
            p
            for p in model.placements
            if p.ident == oid and p.kind in kinds and (not roll_only or p.open.roll)
        ]
        before = {}
        for p in targets:
            v = views[p.label]
            pivot = _vec(v.location)
            before[p.label] = (pivot, spread_along(v.bounds(), pivot, UE_DIR[side]))
        if not uc.apply_pose(a, True):
            failures.append(f"{oid} 계약으로 열기 실패(set_actor_open_amount)")
        views = uc.space_parts(space)
        after = {
            p.label: spread_along(
                views[p.label].bounds(), before[p.label][0], UE_DIR[side]
            )
            for p in targets
        }
        if not uc.apply_pose(a, False):
            failures.append(f"{oid} 계약으로 닫기 실패")
        yield from ((p, before[p.label][1], after[p.label]) for p in targets)

    for oid, side in (expect.get("open_side") or {}).items():
        for p, _, (fwd, back) in measure(oid, ("door_panel",), side, False):
            out[f"{p.label}.open_{side}_cm"] = [round(fwd, 1), round(back, 1)]
            if fwd < DOOR_MIN_SPREAD_CM or back > DOOR_MAX_BACK_CM:
                failures.append(
                    f"{p.label} 열림 방향이 {side} 아님: 앞 {fwd:.1f} cm, 뒤 {back:.1f} cm"
                )
    for oid, side in (expect.get("window_out_side") or {}).items():
        for p, (b0, _), (a0, _) in measure(oid, ("window_panel",), side, True):
            out[f"{p.label}.out_{side}_cm"] = round(a0 - b0, 1)
            if a0 - b0 < SASH_MIN_PUSH_CM:
                failures.append(
                    f"{p.label} 아래 가장자리가 {side} 로 나가지 않음: {a0 - b0:.1f} cm"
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


class CheckRunner:
    """틱 콜백 단계: 건물 원본 열기 → 틱 대기 → 검사 → 공간 레벨 → 틱 대기 → 검사 → 메인 맵 → LI 로드 대기 → 검사.

    - 새로 임포트한 메시는 비동기 빌드가 끝나는 첫 틱 전까지 물리 상태가 없어 트레이스가 모두 빗나감
      (같은 경로에 예전 캐시가 있으면 우연히 맞으므로 동기 검사는 쓰지 않음)
    """

    def __init__(self, model, paths, expect, result, failures):
        self.model, self.paths, self.expect = model, paths, expect
        self.result, self.failures = result, failures
        self.phase = "building"
        self.frames = 0
        self.start = time.monotonic()
        self.handle = None
        self.lis = []
        self.done = set()

    def begin(self) -> None:
        uc.open_level(self.paths.building_path)
        self.handle = unreal.register_slate_post_tick_callback(self.tick)

    def tick(self, _dt) -> None:
        try:
            self.frames += 1
            if self.phase in ("building", "space") and self.frames < SETTLE_FRAMES:
                return
            if self.phase == "building":
                self._check_building()
                uc.open_level(self.paths.li_path)
                self.phase, self.frames = "space", 0
            elif self.phase == "space":
                self._check_space()
                uc.open_level(self.paths.map_path)
                self.lis = [
                    a for a in uc.all_actors() if type(a) is unreal.LevelInstance
                ]
                self.phase, self.start = "main", time.monotonic()
            else:
                self._check_main_map()
        except Exception:  # noqa: BLE001 — 에디터 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
            self.result["error"] = traceback.format_exc()
            finish(self.result, self.failures, self)

    def _check_building(self) -> None:
        packed = [p for p in self.model.placements if p.bundle == "packed"]
        check_extra_actors({p.label for p in packed}, self.failures, "건물 원본")
        actors = check_actors(packed, self.failures, attach=False)
        views = {
            lbl: uc.PartView(lbl, a, a.static_mesh_component)
            for lbl, a in actors.items()
        }
        self.result["building"] = {
            "actors_matched": len(actors),
            "independent": check_independent(
                self.expect, views, self.done, self.failures
            ),
        }
        self.result["meshes"] = check_meshes(self.model, self.paths, self.failures)
        self.result["master_material"] = check_master_material(self.failures)

    def _check_space(self) -> None:
        m = self.model
        loose = [p for p in m.placements if p.bundle == "loose"]
        openings = {f"{uc.OPENING_KINDS[u.kind]}_{u.ident}" for u in m.units.values()}
        building = {f"BPP_{m.config.asset_name}_Building"}
        check_extra_actors(
            {p.label for p in loose} | openings | building, self.failures, "공간 레벨"
        )
        actors = check_actors(loose, self.failures, attach=True)
        views = uc.space_parts(m.config.space_id)
        self.result["space"] = {
            "packed": check_packed(m, self.failures),
            "openings": check_openings(m, self.failures),
            "unit_parts_matched": check_unit_parts(m, views, self.failures),
            "loose_matched": len(actors),
            "independent": check_independent(
                self.expect, views, self.done, self.failures
            ),
            "traces": check_traces(self.expect, PackedIndex(m), self.failures),
            "camera_clearance": check_camera_clearance(m, self.failures),
        }
        check_independent_done(self.expect, self.done, self.failures)
        self.result["actors_matched"] = (
            self.result["building"]["actors_matched"]
            + self.result["space"]["unit_parts_matched"]
            + len(actors)
        )

    def _check_main_map(self) -> None:
        waited = time.monotonic() - self.start
        loaded = bool(self.lis) and all(li.is_loaded() for li in self.lis)
        if not loaded and waited < LOAD_TIMEOUT_S:
            return
        want = uc.expected_space_actors(self.model)
        n_space = len(uc.space_actors(self.paths.space_id))
        if n_space < want and loaded and waited < LOAD_TIMEOUT_S:
            return  # 로드 직후 액터 등록 대기
        world_asset = (
            self.lis[0].get_world_asset().get_path_name() if self.lis else None
        )
        self.result["main_map"] = {
            "level_instances": len(self.lis),
            "loaded": loaded,
            "space_actors_in_li": n_space,
            "expected_space_actors": want,
            "world_asset": world_asset,
            "wait_s": round(waited, 1),
        }
        if len(self.lis) != 1:
            self.failures.append(f"메인 맵 LI 액터 수 {len(self.lis)}(기대 1)")
        if not loaded:
            self.failures.append(f"LI 로드 안 됨({LOAD_TIMEOUT_S:.0f}s)")
        if world_asset and not world_asset.startswith(self.paths.li_path):
            self.failures.append(f"LI world_asset {world_asset} ≠ {self.paths.li_path}")
        if n_space != want:
            self.failures.append(
                f"LI 안 공간 액터 {n_space} ≠ PLA 1 + 문창 BP + loose = {want}"
            )
        self.result["default_maps"] = check_default_maps(self.paths, self.failures)
        self.result["env_lights"] = check_env_lights(self.failures)
        self.result["render_cvars"] = check_render_cvars(self.failures)
        # 열림 방향은 로드된 LI 안 BP 를 계약으로 열어 보고 저장하지 않음(LI 레벨을 더럽히지 않게 메인 맵에서)
        self.result["open_directions"] = check_open_directions(
            self.model, self.expect, self.failures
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
