"""공간 부품 모델링(블렌더 bpy): 공간 폴더 → 부품 메시(.blend 하나) + 메시별 FBX.

실행(창 없이, 보통 run_space.py 가 부름):
  blender.exe -b --factory-startup --python blender_build_parts.py -- --space <공간 폴더> --out <build/id> [--render <PNG>]
- 부품마다 원점=피벗 메시. 종류별 컬렉션에 늘어놓아 <out>/parts.blend 로 저장(건물 조립 없음)
- FBX 는 <out>/fbx/<메시 이름>.fbx(객체를 원점에 두고 내보냄), 재질 칸 이름 = 재질 이름
- 결과 JSON(<out>/results/parts.json): ok, 부품 수, 1 mm 경계 대조, 재현 정보(블렌더·PyYAML 버전, 입력 sha256,
  부품별 형상 해시, FBX sha256), 실행 nonce(SPACE_RUN_NONCE)
- 증분 내보내기 없음(사용자 결정: 최적화는 나중)
"""

import argparse
import hashlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / ".pylib"))

import bmesh
import bpy
import yaml
from spacekit import parts as P
from spacekit.model import build_model

TOL_M = 0.001
# 재질 칸 → 뷰포트 색(렌더 확인용, 언리얼 재질은 언리얼 스크립트가 따로 만듦)
SLOT_COLORS = {
    P.SLOT_WALL: (0.85, 0.85, 0.83, 1),
    P.SLOT_FLOOR: (0.4, 0.38, 0.36, 1),
    P.SLOT_CEILING: (0.92, 0.92, 0.9, 1),
    P.SLOT_DOOR: (0.95, 0.95, 0.93, 1),
    P.SLOT_FRAME_DARK: (0.2, 0.21, 0.22, 1),
    P.SLOT_FRAME_WHITE: (0.95, 0.95, 0.95, 1),
    P.SLOT_GLASS: (0.55, 0.75, 0.8, 0.4),
    P.SLOT_METAL: (0.7, 0.7, 0.72, 1),
    P.SLOT_LED_HOUSING: (0.95, 0.95, 0.95, 1),
    P.SLOT_EMISSIVE: (1.0, 1.0, 0.9, 1),
}
RENDER_KINDS = (
    "door_frame",
    "door_leaf",
    "window_frame",
    "window_sash",
    "led",
    "glass",
)
KIND_ORDER = [
    "floor",
    "wall",
    "column",
    "ceiling",
    "door_frame",
    "door_leaf",
    "window_frame",
    "window_sash",
    "led",
]
INPUT_FILES = ("floorplan.yaml", "scene.yaml")


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="공간 부품 모델링(블렌더)")
    p.add_argument(
        "--space", type=Path, required=True, help="공간 폴더(floorplan.yaml 있는 곳)"
    )
    p.add_argument("--out", type=Path, required=True, help="생성물 폴더(build/<id>)")
    p.add_argument(
        "--result",
        type=Path,
        default=None,
        help="결과 JSON(기본: <out>/results/parts.json)",
    )
    p.add_argument(
        "--render", type=Path, default=None, help="부품 렌더 PNG(없으면 생략)"
    )
    return p.parse_args(argv)


def reset_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = 1.0


def material(slot: str) -> bpy.types.Material:
    mat = bpy.data.materials.get(slot)
    if mat is None:
        mat = bpy.data.materials.new(slot)
        mat.diffuse_color = SLOT_COLORS[slot]
    return mat


def box_faces(b: P.Box):
    """상자 꼭짓점과 바깥 향한 면(plane_down 이면 아래 향한 사각 하나)"""
    if b.plane_down:
        v = [
            (b.x0, b.y0, b.z0),
            (b.x0, b.y1, b.z0),
            (b.x1, b.y1, b.z0),
            (b.x1, b.y0, b.z0),
        ]
        return v, [(0, 1, 2, 3)]
    v = [(x, y, z) for z in (b.z0, b.z1) for y in (b.y0, b.y1) for x in (b.x0, b.x1)]
    # 인덱스: x 비트0, y 비트1, z 비트2
    faces = [
        (0, 2, 3, 1),
        (4, 5, 7, 6),
        (0, 1, 5, 4),
        (2, 6, 7, 3),
        (0, 4, 6, 2),
        (1, 3, 7, 5),
    ]
    return v, faces


def make_part(part: P.Part, collection) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(part.name)
    bm = bmesh.new()
    slots = part.slots()
    for b in part.boxes:
        verts, faces = box_faces(b)
        bv = [bm.verts.new(p) for p in verts]
        for f in faces:
            face = bm.faces.new([bv[i] for i in f])
            face.material_index = slots.index(b.slot)
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    for s in slots:
        mesh.materials.append(material(s))
    obj = bpy.data.objects.new(part.name, mesh)
    collection.objects.link(obj)
    return obj


def shape_hash(obj) -> str:
    """꼭짓점(0.1 mm 반올림)·면 꼭짓점 순서·재질 칸 이름의 sha256"""
    mesh = obj.data
    h = hashlib.sha256()
    for v in mesh.vertices:
        h.update((",".join(str(round(c * 10000)) for c in v.co) + ";").encode())
    names = [m.name for m in mesh.materials]
    for poly in mesh.polygons:
        h.update(
            (
                ",".join(str(i) for i in poly.vertices)
                + f":{names[poly.material_index]};"
            ).encode()
        )
    return h.hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def measured_bounds(obj) -> list[float]:
    vs = [v.co for v in obj.data.vertices]
    return [
        min(v.x for v in vs),
        min(v.y for v in vs),
        min(v.z for v in vs),
        max(v.x for v in vs),
        max(v.y for v in vs),
        max(v.z for v in vs),
    ]


def export_fbx(obj, path: Path) -> None:
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    saved = obj.location.copy()
    obj.location = (0.0, 0.0, 0.0)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    try:
        bpy.ops.export_scene.fbx(
            filepath=str(path),
            use_selection=True,
            object_types={"MESH"},
            apply_unit_scale=True,
            apply_scale_options="FBX_SCALE_NONE",
            bake_space_transform=False,
            mesh_smooth_type="FACE",
            use_mesh_modifiers=False,
            add_leaf_bones=False,
            bake_anim=False,
            path_mode="STRIP",
        )
    finally:
        obj.location = saved
        obj.select_set(False)


def layout(objs_by_kind: dict) -> None:
    """종류별 줄로 늘어놓기(보기용, 내보내기는 원점 기준)"""
    y = 0.0
    for kind in sorted(objs_by_kind, key=_kind_key):
        x, depth = 0.0, 0.0
        for obj in objs_by_kind[kind]:
            b = measured_bounds(obj)
            obj.location = (x - b[0], y - b[1], 0.0)
            x += (b[3] - b[0]) + 0.5
            depth = max(depth, b[4] - b[1])
        y += depth + 1.0


def _kind_key(kind: str) -> tuple[int, str]:
    return (KIND_ORDER.index(kind) if kind in KIND_ORDER else len(KIND_ORDER), kind)


def render(path: Path) -> None:
    import mathutils

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.light = "STUDIO"
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    scene.render.film_transparent = False
    scene.world = bpy.data.worlds.new("World")
    # 벽·바닥이 화면을 다 차지하므로 문·창·LED 부품만 렌더
    objs = []
    for o in scene.objects:
        if o.type != "MESH":
            continue
        small = o.users_collection[0].name in RENDER_KINDS
        o.hide_render = not small
        if small:
            objs.append(o)
    lo = [min(o.location[i] + measured_bounds(o)[i] for o in objs) for i in range(3)]
    hi = [
        max(o.location[i] + measured_bounds(o)[i + 3] for o in objs) for i in range(3)
    ]
    center = [(a + b) / 2 for a, b in zip(lo, hi)]
    cam_data = bpy.data.cameras.new("Cam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = max(hi[0] - lo[0], (hi[1] - lo[1]) * 1.9) * 1.1
    cam = bpy.data.objects.new("Cam", cam_data)
    scene.collection.objects.link(cam)
    direction = mathutils.Vector((0.35, -1.0, 0.9)).normalized()
    cam.location = mathutils.Vector(center) + direction * 60
    cam.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
    cam_data.clip_end = 500
    scene.camera = cam
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(cam)


def run(args: argparse.Namespace) -> dict:
    t0 = time.perf_counter()
    model = build_model(args.space)
    fbx_dir = args.out / "fbx"
    fbx_dir.mkdir(parents=True, exist_ok=True)
    for old in fbx_dir.glob("*.fbx"):
        old.unlink()
    reset_scene()
    cols: dict[str, object] = {}
    objs_by_kind: dict[str, list] = {}
    mismatches, parts_out = [], {}
    for name in sorted(model.parts):
        part = model.parts[name]
        if part.kind not in cols:
            c = bpy.data.collections.new(part.kind)
            bpy.context.scene.collection.children.link(c)
            cols[part.kind] = c
        obj = make_part(part, cols[part.kind])
        objs_by_kind.setdefault(part.kind, []).append(obj)
        got = measured_bounds(obj)
        exp = list(part.bounds())
        if any(abs(g - e) > TOL_M for g, e in zip(got, exp)):
            mismatches.append({"mesh": name, "got": got, "expected": exp})
        fbx = fbx_dir / f"{name}.fbx"
        export_fbx(obj, fbx)
        parts_out[name] = {
            "kind": part.kind,
            "boxes": len(part.boxes),
            "slots": part.slots(),
            "nanite": part.nanite,
            "bounds_m": [round(v, 4) for v in got],
            "shape_sha256": shape_hash(obj),
            "fbx_sha256": file_sha256(fbx),
            "fbx_bytes": fbx.stat().st_size,
        }
    layout(objs_by_kind)
    blend = args.out / "parts.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
    inputs = {
        n: file_sha256(args.space / n)
        for n in INPUT_FILES
        if (args.space / n).is_file()
    }
    result = {
        "ok": not mismatches,
        "parts": len(parts_out),
        "placements": len(model.placements),
        "blend": str(blend),
        "blend_sha256": file_sha256(blend),
        "fbx_dir": str(fbx_dir),
        "versions": {"blender": bpy.app.version_string, "pyyaml": yaml.__version__},
        "inputs_sha256": inputs,
        "mismatches": mismatches,
        "meshes": parts_out,
    }
    if args.render:
        render(args.render)
        result["render"] = str(args.render)
    result["seconds"] = round(time.perf_counter() - t0, 1)
    return result


def _utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    args = parse_args(argv)
    result_path = args.result or (args.out / "results" / "parts.json")
    try:
        result = run(args)
    except Exception:  # noqa: BLE001 — 블렌더 안 최상위: 어떤 실패든 결과 JSON 에 남기고 종료
        result = {"ok": False, "error": traceback.format_exc()}
    result["nonce"] = os.environ.get("SPACE_RUN_NONCE", "")
    result_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = result_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, result_path)
    print(f"부품 모델링 결과: {result_path} ok={result['ok']}", file=sys.stderr)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    _utf8_streams()
    sys.exit(main())
