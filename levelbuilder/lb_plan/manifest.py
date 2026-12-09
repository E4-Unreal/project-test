"""SpaceModel → LevelBuilder 조립 명세(JSON, 언리얼 FLevelBuilderManifest 형식).

- 키는 언리얼 구조체 필드 이름(PascalCase). 같은 입력이면 같은 파일(키 순서·반올림 고정)
- 재질은 자리만 둔다(Meshes[].Materials 빈 매핑). 공용 재질을 확인한 lb_build.py 가 채운다
- 문·창: 공유 BP 마다 Blueprints 한 번, 개구부마다 Openings 한 번
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .model import LOOSE, PACKED, Placement, SpaceModel, Unit

SCHEMA_VERSION = 1
SPACES_ROOT = "/Game/Spaces"
SPACE_TAG = "Space:"
ELEM_TAG = "Space.Elem:"
KIND_TAG = "Space.Kind:"
GROUP_TAG = "Space.Group:"
RECT_LIGHT_RADIUS_CM = 900.0
RECT_LIGHT_PITCH = -90.0  # 아래를 봄
DIGITS = 4


def _num(v: float) -> float:
    return round(float(v), DIGITS) + 0.0


def _vec(v) -> dict:
    return {"X": _num(v[0]), "Y": _num(v[1]), "Z": _num(v[2])}


def _rot(yaw: float, pitch: float = 0.0) -> dict:
    return {"Pitch": _num(pitch), "Yaw": _num(yaw), "Roll": 0.0}


def tags(space_id: str, ident: str, kind: str, groups=()) -> list[str]:
    """액터 태그(lb_unreal.SpacePaths.tags 와 같은 규칙)"""
    return [
        f"{SPACE_TAG}{space_id}",
        f"{ELEM_TAG}{ident}",
        f"{KIND_TAG}{kind}",
        *(f"{GROUP_TAG}{g}" for g in groups),
    ]


def _placement(model: SpaceModel, p: Placement) -> dict:
    out = {
        "Label": p.label,
        "Mesh": p.mesh or "",
        "Location": _vec(p.location),
        "Folder": p.folder,
        "Tags": tags(model.config.space_id, p.ident, p.kind, p.groups),
        "Mobility": "Movable" if p.movable or p.kind == "rect_light" else "Static",
        # PLA 안은 붙이기가 없다(유리는 본체와 같은 피벗·위치라 그대로 놓아도 된다)
        "AttachTo": (p.attach_to or "") if p.bundle == LOOSE else "",
    }
    if p.kind == "rect_light":
        out.update(
            {
                "Light": "rect",
                "LightLumens": _num(p.light["lumens"]),
                "LightWidthCm": _num(p.light["width_cm"]),
                "LightHeightCm": _num(p.light["height_cm"]),
                "LightRadiusCm": RECT_LIGHT_RADIUS_CM,
                "Rotation": _rot(0.0, RECT_LIGHT_PITCH),
            }
        )
    else:
        out["Rotation"] = _rot(p.yaw)
    return out


def _blueprint(u: Unit) -> dict:
    return {
        "BlueprintName": u.blueprint,
        "Kind": "Door" if u.kind == "door" else "Window",
        "ParentClass": u.parent_class,
        "ComponentClass": u.component_class,
        "Spec": {
            "Version": 1,
            "Id": u.blueprint,
            "Kind": "Door" if u.kind == "door" else "Window",
            "Parts": [
                {"ComponentName": x.name, "Role": x.role, "Motion": x.motion}
                for x in u.parts
            ],
        },
        "Parts": [
            {
                "Name": x.name,
                "Mesh": x.mesh,
                "Parent": x.parent,
                "Location": _vec(x.location),
                "Rotation": _rot(x.yaw),
                "Movable": x.movable,
            }
            for x in u.parts
        ],
    }


def _opening(model: SpaceModel, u: Unit) -> dict:
    return {
        "Id": u.ident,
        "Label": f"{'Door' if u.kind == 'door' else 'Window'}_{u.ident}",
        "BlueprintName": u.blueprint,
        "Location": _vec(u.location),
        "Rotation": _rot(u.yaw),
        "Folder": u.folder,
        "Tags": tags(model.config.space_id, u.ident, u.kind),
    }


def build_manifest(model: SpaceModel, fbx_dir: Path) -> dict:
    """조립 명세 dict(JSON 으로 그대로 쓴다). fbx_dir: 부품 FBX 폴더(build/<id>/fbx)"""
    asset = model.config.asset_name
    blueprints: dict[str, dict] = {}
    for u in sorted(model.units.values(), key=lambda u: u.ident):
        blueprints.setdefault(u.blueprint, _blueprint(u))
    return {
        "SchemaVersion": SCHEMA_VERSION,
        "Root": f"{SPACES_ROOT}/{asset}",
        "AssetName": asset,
        "Meshes": [
            {
                "Name": name,
                "File": str(Path(fbx_dir) / f"{name}.fbx"),
                "Asset": "",
                "Nanite": part.nanite,
                "Collision": part.collision,
                "Materials": {},
            }
            for name, part in sorted(model.parts.items())
        ],
        "Blueprints": [blueprints[k] for k in sorted(blueprints)],
        "BuildingLabel": f"BPP_{asset}_Building",
        "BuildingFolder": "Structure",
        "BuildingTags": [f"{SPACE_TAG}{model.config.space_id}", f"{KIND_TAG}building"],
        "Packed": [
            _placement(model, p) for p in model.placements if p.bundle == PACKED
        ],
        "Loose": [_placement(model, p) for p in model.placements if p.bundle == LOOSE],
        "Openings": [
            _opening(model, u)
            for u in sorted(model.units.values(), key=lambda u: u.ident)
        ],
    }


def write_manifest(manifest: dict, path: Path) -> Path:
    """원자적으로 쓴다(임시 파일 → 교체)"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return path
