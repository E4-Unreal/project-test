"""도면 YAML(floorplan.yaml) 읽기·검증: 벽(L 연장), 방 윤곽, 개구부.

- 개구부 offset: 벽 from 에서 개구부 중심까지 거리(anchor 무시)
- panels.rows: 아래→위 칸 높이, cols: 벽 from→to 칸 폭, operation: 아래 행부터
- 벽 끝: 다른 벽 끝과 만나면(L) 상대 벽 두께 절반만큼 늘림, 다른 벽 몸체에 닿으면(T) 그대로
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import yaml

from .coords import EPS


@dataclass(frozen=True)
class Wall:
    """중심선 벽(끝 연장 반영)"""

    ident: str
    start: tuple[float, float]  # 늘린 시작점
    direction: tuple[float, float]  # 단위 벡터
    length: float  # 늘린 길이
    thickness: float
    ext_start: float  # 시작 쪽으로 늘린 길이
    height: float
    exterior: bool

    @property
    def angle(self) -> float:
        return math.degrees(math.atan2(self.direction[1], self.direction[0]))

    def point(self, along: float, side: float = 0.0) -> tuple[float, float]:
        """늘린 시작점 기준 벽 방향 along, 왼쪽 법선 side 만큼 간 원본 좌표"""
        dx, dy = self.direction
        return (
            self.start[0] + dx * along - dy * side,
            self.start[1] + dy * along + dx * side,
        )

    @property
    def left_normal(self) -> tuple[float, float]:
        """벽 진행 방향의 왼쪽 법선(원본 좌표)"""
        return (-self.direction[1], self.direction[0])


@dataclass(frozen=True)
class Room:
    """축 정렬 직사각형 방"""

    ident: str
    name: str
    x0: float
    y0: float
    x1: float
    y1: float
    ceiling: float

    @property
    def center(self) -> tuple[float, float]:
        return ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)


@dataclass(frozen=True)
class Opening:
    """벽 개구부(문·창)"""

    ident: str
    kind: str  # door | window
    wall: str
    along0: float  # 늘린 벽 시작점 기준 개구부 시작
    width: float
    sill: float
    height: float
    rows: tuple[float, ...]
    cols: tuple[float, ...]
    operation: tuple[tuple[str, ...], ...]
    room: str
    swing: str = ""
    open_angle: float | None = None  # 도, 없으면 scene opening_defaults
    open_to: str = ""  # 창만: inside | outside(기본 바깥)
    open_distance: float | None = None  # m, 미닫이 이동(기본 칸 폭 절반)
    parent: str = ""  # 문·창 BP 부모 클래스(언리얼 경로), 없으면 scene level_builder
    component: str = ""  # 계약 구현 컴포넌트 클래스, 없으면 scene level_builder

    @property
    def along1(self) -> float:
        return self.along0 + self.width


def load_floorplan(path: Path) -> dict:
    """도면 YAML 읽기(safe_load 전용)"""
    with open(path, encoding="utf-8") as f:
        doc = yaml.safe_load(f)
    if not isinstance(doc, dict) or doc.get("schema_version") != 1:
        raise ValueError(f"도면 읽기 실패: schema_version 1 아님 ({path})")
    if len(doc.get("levels", [])) != 1:
        raise ValueError(f"도면 읽기 실패: 층 1개만 지원 ({path})")
    return doc


def _close(a, b) -> bool:
    return abs(a[0] - b[0]) < EPS and abs(a[1] - b[1]) < EPS


def build_walls(
    level: dict, default_t: float, exterior_ids: set[str]
) -> dict[str, Wall]:
    """벽 중심선 → L 연장 반영한 Wall"""
    raw = level["walls"]
    known = {w["id"] for w in raw}
    unknown = sorted(exterior_ids - known)
    if unknown:
        raise ValueError(f"외벽 지정 실패: 도면에 없는 벽 {unknown}")
    out = {}
    for w in raw:
        a, b = tuple(w["from"]), tuple(w["to"])
        t = float(w.get("thickness", default_t))
        exts = []
        for end in (a, b):
            ext = 0.0
            for o in raw:
                if o is w:
                    continue
                if _close(end, tuple(o["from"])) or _close(end, tuple(o["to"])):
                    ext = max(ext, float(o.get("thickness", default_t)) / 2)
            exts.append(ext)
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        out[w["id"]] = Wall(
            ident=w["id"],
            start=(a[0] - d[0] * exts[0], a[1] - d[1] * exts[0]),
            direction=d,
            length=length + exts[0] + exts[1],
            thickness=t,
            ext_start=exts[0],
            height=float(level["height"]),
            exterior=w["id"] in exterior_ids,
        )
    return out


def read_rooms(level: dict) -> dict[str, Room]:
    """spaces → 직사각형 방(축 정렬 4꼭짓점만)"""
    rooms = {}
    for s in level["spaces"]:
        pts = [(float(p[0]), float(p[1])) for p in s["outline"]]
        xs = sorted({round(p[0], 6) for p in pts})
        ys = sorted({round(p[1], 6) for p in pts})
        corners = {(round(p[0], 6), round(p[1], 6)) for p in pts}
        if len(pts) != 4 or len(xs) != 2 or len(ys) != 2 or len(corners) != 4:
            raise ValueError(
                f"방 {s['id']} 읽기 실패: 직사각형 방만 지원(축 정렬 4꼭짓점)"
            )
        rooms[s["id"]] = Room(
            ident=s["id"],
            name=str(s.get("name", s["id"])),
            x0=xs[0],
            y0=ys[0],
            x1=xs[1],
            y1=ys[1],
            ceiling=float(s.get("ceiling_height", level["height"])),
        )
    return rooms


def boundary_walls(
    rooms: dict[str, Room], walls: dict[str, Wall]
) -> dict[str, tuple[str, ...]]:
    """방마다 경계 벽: 윤곽 변과 평행하고 중심선이 벽 두께/2 + 1 cm 안에 있는 벽"""
    out = {}
    for rid, r in rooms.items():
        hits = []
        for wid, w in walls.items():
            tol = w.thickness / 2 + 0.01 + EPS
            horizontal = abs(w.direction[1]) < EPS
            vertical = abs(w.direction[0]) < EPS
            if horizontal:
                line = w.start[1]
                lo, hi = sorted((w.point(0)[0], w.point(w.length)[0]))
                near = min(abs(line - r.y0), abs(line - r.y1)) <= tol
                overlap = lo < r.x1 - EPS and hi > r.x0 + EPS
            elif vertical:
                line = w.start[0]
                lo, hi = sorted((w.point(0)[1], w.point(w.length)[1]))
                near = min(abs(line - r.x0), abs(line - r.x1)) <= tol
                overlap = lo < r.y1 - EPS and hi > r.y0 + EPS
            else:
                continue
            if near and overlap:
                hits.append(wid)
        out[rid] = tuple(sorted(hits))
    return out


def _assign_room(
    op_id: str,
    wall: Wall,
    center_along: float,
    rooms: dict[str, Room],
    boundary: dict[str, tuple[str, ...]],
    opening_rooms: dict[str, str],
) -> str:
    """경계 벽에 그 벽이 있고 개구부 중심이 벽 방향으로 방 범위 안인 방. 둘 이상이면 opening_rooms 로 결정"""
    cx, cy = wall.point(center_along)
    along_x = abs(wall.direction[0]) > 0.5
    hits = []
    for rid, r in rooms.items():
        inside = (
            (r.x0 - EPS <= cx <= r.x1 + EPS)
            if along_x
            else (r.y0 - EPS <= cy <= r.y1 + EPS)
        )
        if wall.ident in boundary.get(rid, ()) and inside:
            hits.append(rid)
    if op_id in opening_rooms:
        chosen = opening_rooms[op_id]
        if chosen not in hits:
            raise ValueError(
                f"개구부 {op_id} 방 배정 실패: opening_rooms {chosen} 이 후보 {hits} 에 없음"
            )
        return chosen
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise ValueError(
            f"개구부 {op_id} 방 배정 실패: 벽 {wall.ident} 를 경계로 하는 방 없음"
        )
    raise ValueError(
        f"개구부 {op_id} 방 배정 실패: 두 방 사이 벽 {wall.ident}(후보 {hits}). scene.yaml opening_rooms 에 지정 필요"
    )


SWINGS = ("double-left", "double-right")


def build_openings(
    level: dict,
    walls: dict[str, Wall],
    rooms: dict[str, Room],
    boundary: dict[str, tuple[str, ...]],
    opening_rooms: dict[str, str],
) -> dict[str, Opening]:
    """개구부 → 범위·칸·방 배정 검증한 Opening"""
    out = {}
    ids = {o["id"] for o in level["openings"]}
    unknown = sorted(set(opening_rooms) - ids)
    if unknown:
        raise ValueError(f"opening_rooms 읽기 실패: 도면에 없는 개구부 {unknown}")
    for o in level["openings"]:
        wall = walls[o["wall"]]
        width, height = float(o["width"]), float(o["height"])
        center = wall.ext_start + float(o["offset"])
        along0 = center - width / 2
        if along0 < -EPS or along0 + width > wall.length + EPS:
            raise ValueError(f"개구부 {o['id']} 벽 {wall.ident} 범위 밖")
        panels = o.get("panels") or {}
        rows = tuple(float(v) for v in panels.get("rows", [height]))
        cols = tuple(float(v) for v in panels.get("cols", [width]))
        op = tuple(
            tuple(r)
            for r in panels.get("operation", [["fixed"] * len(cols)] * len(rows))
        )
        swing = ""
        if o["type"] == "window":
            if abs(sum(rows) - height) > EPS or abs(sum(cols) - width) > EPS:
                raise ValueError(f"창 {o['id']} 칸 합계가 크기와 다름")
            if len(op) != len(rows) or any(len(r) != len(cols) for r in op):
                raise ValueError(f"창 {o['id']} operation 모양이 rows×cols 와 다름")
        elif o["type"] == "door":
            swing = str(o.get("swing", ""))
            if swing not in SWINGS:
                raise ValueError(
                    f"문 {o['id']} swing 읽기 실패: {swing!r}(지원 {list(SWINGS)}, 문짝 2장 쌍여닫이만 지원)"
                )
        else:
            raise ValueError(
                f"개구부 {o['id']} type 읽기 실패: {o['type']!r}(door|window)"
            )
        motion = _opening_motion(o)
        out[o["id"]] = Opening(
            ident=o["id"],
            kind=o["type"],
            wall=wall.ident,
            along0=along0,
            width=width,
            sill=float(o.get("sill", 0.0)),
            height=height,
            rows=rows,
            cols=cols,
            operation=op,
            room=_assign_room(o["id"], wall, center, rooms, boundary, opening_rooms),
            swing=swing,
            parent=str(o.get("parent") or ""),
            component=str(o.get("component") or ""),
            **motion,
        )
    return out


OPEN_TO = ("inside", "outside")


def _opening_motion(o: dict) -> dict:
    """개구부 동작 설정(open_angle·open_to·open_distance) 검증"""
    ident, kind = o["id"], o["type"]
    out: dict = {}
    if "open_angle" in o:
        a = float(o["open_angle"])
        if not 0.0 < a <= 180.0:
            raise ValueError(
                f"개구부 {ident} open_angle {a} 범위 밖: 0 보다 크고 180 이하(도)로 지정"
            )
        out["open_angle"] = a
    if "open_to" in o:
        if kind == "door":
            raise ValueError(
                f"문 {ident} open_to 지정 불가: 문의 여는 방향은 swing(double-left|double-right)으로 정함"
            )
        to = str(o["open_to"])
        if to not in OPEN_TO:
            raise ValueError(
                f"창 {ident} open_to {to!r} 읽기 실패: inside|outside 중 하나"
            )
        out["open_to"] = to
    if "open_distance" in o:
        d = float(o["open_distance"])
        if d <= 0.0:
            raise ValueError(
                f"개구부 {ident} open_distance {d} 범위 밖: 0 보다 큰 m 로 지정"
            )
        out["open_distance"] = d
    return out
