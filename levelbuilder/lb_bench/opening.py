"""여닫이 테스트 시퀀스 계획(순수): 개구부·사례마다 LS_<Asset>_Bench_Open_<ID>_<사례>.

- 사례: 움직이는 부품(문짝·창짝)마다 하나 + 둘 이상이면 동시(All). 하나뿐이면 All 하나
  - 시퀀스 이름에서 `_Bench_Open_` 뒤 첫 `_` 앞이 ID 라서 ID 에 `_` 가 있으면 오류
  - 판정 상자(judge_box): 그 사례에서 움직이는 부품과 자식 유리만 쓸고 지나가는 상자를 면 카메라에 투영(고정 틀·칸 제외).
    카메라·전체 보임(screen_box)은 개구부 전체 상자

- 타임라인 10 s: 예열 3 s → 한 주기 7 s(닫힘 1 → 여는 중 2 → 열림 1 → 닫는 중 2 → 끝 닫힘 1 s)
  - 구동 액터 OpenAmount 키(LINEAR): 3·4·6·7·9·10 s = 0·0·1·1·0·0
- 카메라 두 대(push·pull, lb_plan/opening_camera.py)가 같은 한 주기를 찍음: 카메라 컷은 0~끝 push 하나(실시간 측정은
  push 만 그림), 녹화는 MRQ 모든 카메라 렌더로 두 카메라를 같은 순간에 찍고 좌우로 붙임(lb_bench/video.py)
- 구간 마커: warmup, closed·opening·open·closing·closed_end(면 공통). 구간은 [마커 i, 마커 i+1), 마지막은 시퀀스 끝까지
- 대표 프레임: 구간 가운데(닫힘 3.5·여는 중 5·열림 6.5·닫는 중 8·끝 닫힘 9.5 s), 카메라(면)마다
- 판정 기준(실행기):
  - 움직임(화면): 면마다 판정 상자 안 평균 화소 차이 max(닫힘 대 여는 중, 닫힘 대 열림) > 10/255
    (미닫이 All 은 끝까지 열면 두 짝이 자리를 바꿔 열림이 닫힘과 비슷하므로 여는 중도 봄)
  - 제자리 복귀·사례 부품만 열림(부품 자세, 구동 액터 로그): 매 주기 움직이는 부품 전체가 기준 대비 ≤ 0.1 cm·0.1° 로
    돌아오고, 열림 때 사례 부품은 ≥ 1 cm 또는 ≥ 1°, 나머지는 ≤ 0.1 cm·0.1°. 화소 복귀(닫힘 대 끝 닫힘)는 Lumen 밝기
    지연·품질 설정·GPU 에 따라 PC 마다 갈려 참고값(returned_pixels)으로만 남김
"""

from __future__ import annotations

import re
from dataclasses import asdict

from lb_plan.opening_camera import (
    moving_parts,
    opening_views,
    project_box,
    swept_box,
)

WARMUP_S = 3.0
CYCLE = (
    ("closed", 1.0, 0.0),
    ("opening", 2.0, None),
    ("open", 1.0, 1.0),
    ("closing", 2.0, None),
    ("closed_end", 1.0, 0.0),
)
CYCLE_S = sum(d for _, d, _ in CYCLE)
TOTAL_S = WARMUP_S + CYCLE_S
MOVED_MIN = 10.0  # 0~255
POSE = {
    "pose_cycles": 1,
    "pose_tol_cm": 0.1,
    "pose_tol_deg": 0.1,
    "pose_open_min_cm": 1.0,
    "pose_open_min_deg": 1.0,
}
TAG_PREFIX = "Space.Elem:"
ALL_CASE = "All"
CASE_NAME = re.compile(r"[A-Za-z0-9_]+")


def opening_cases(unit) -> dict[str, list[str]]:
    """사례 이름 → 움직이는 부품 목록(부품마다 하나 + 둘 이상이면 All, 하나뿐이면 All 하나)"""
    if "_" in unit.ident:
        raise ValueError(
            f"개구부 {unit.ident} 사례 계획 실패: ID 에 '_' 사용 불가(시퀀스 이름에서 ID·사례를 '_' 로 가름)"
        )
    parts = moving_parts(unit)
    cases = {} if len(parts) < 2 else {p: [p] for p in parts}
    if parts:
        cases[ALL_CASE] = parts
    for name in cases:
        if not CASE_NAME.fullmatch(name):
            raise ValueError(
                f"개구부 {unit.ident} 사례 이름 {name!r} 사용 불가: [A-Za-z0-9_]+ 만"
            )
    return cases


def timeline() -> tuple[list, list, dict]:
    """(OpenAmount 키 [[s, 값]], 마커 [[이름, s]], 대표 프레임 {구간: s}), 면 공통"""
    keys, markers, frames = [], [["warmup", 0.0]], {}
    t = WARMUP_S
    for name, dur, value in CYCLE:
        markers.append([name, t])
        frames[name] = t + dur / 2
        if value is not None:
            keys.append([t, value])
            keys.append([t + dur, value])
        t += dur
    # 겹치는 키(구간 경계) 하나로
    dedup = []
    for k in keys:
        if not dedup or dedup[-1] != k:
            dedup.append(k)
    return dedup, markers, frames


def _clip(box, outer) -> list[float]:
    """판정 상자를 전체 상자 투영 안으로(부분 상자라 수학적으로는 안이고, 반올림 차 1e-4 만 자름)"""
    return [
        max(box[0], outer[0]),
        max(box[1], outer[1]),
        min(box[2], outer[2]),
        min(box[3], outer[3]),
    ]


def opening_plans(model, folder: str, fov: float = 90.0) -> dict:
    """개구부 id → 계획(카메라 두 면, 키, 마커, 대표 프레임, 판정 기준, 사례별 시퀀스·부품·판정 상자)"""
    keys, markers, frames = timeline()
    out = {}
    for oid, faces in opening_views(model, fov).items():
        unit = model.units[oid]
        cases = {}
        for name, parts in opening_cases(unit).items():
            box = swept_box(model, unit, set(parts))
            cases[name] = {
                "sequence": f"{folder}/LS_{model.config.asset_name}_Bench_Open_{oid}_{name}",
                "target_part": "" if name == ALL_CASE else parts[0],
                "parts": parts,
                "judge_box": {
                    f: _clip(project_box(v, box), v.screen_box)
                    for f, v in faces.items()
                },
            }
        if not cases:
            continue  # 움직이는 부품 없는 개구부(고정 창)는 여닫이 시퀀스 없음
        out[oid] = {
            "target_tag": f"{TAG_PREFIX}{oid}",
            "total_s": TOTAL_S,
            "keys": keys,
            "markers": markers,
            "frames_s": frames,
            "moved_min": MOVED_MIN,
            **POSE,
            "faces": {
                f: {
                    **asdict(v),
                    "eye_ue": list(v.eye_ue),
                    "box_ue": list(v.box_ue),
                    "screen_box": list(v.screen_box),
                    "pitch": 0.0,
                }
                for f, v in faces.items()
            },
            "cases": cases,
        }
    return out


def room_markers(ranges: dict) -> list:
    """회전 시퀀스 구간 범위 {이름: [시작, 끝]} → 마커 [[이름, 시작 s]](시작 순)"""
    return sorted(([name, r[0]] for name, r in ranges.items()), key=lambda m: m[1])
