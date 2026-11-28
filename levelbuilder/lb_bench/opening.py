"""여닫이 테스트 시퀀스 계획(순수): 개구부마다 LS_<Asset>_Bench_Open_<ID>.

- 타임라인 17 s: 예열 3 s → open 면 한 주기 7 s → back 면 한 주기 7 s
  - 한 주기: 닫힘 1 s → 여는 중 2 s → 열림 1 s → 닫는 중 2 s → 닫힘 1 s
  - 구동 액터 OpenAmount 키(LINEAR): open 면 3·4·6·7·9·10 s = 0·0·1·1·0·0, back 면 10·11·13·14·16·17 s = 0·0·1·1·0·0
- 카메라 컷: 0~10 s open 면 카메라, 10~17 s back 면 카메라(lb_plan/opening_camera.py)
- 구간 마커: warmup, <면>.closed·opening·open·closing·closed_end. 구간은 [마커 i, 마커 i+1), 마지막은 시퀀스 끝까지
- 대표 프레임: 면마다 구간 가운데(닫힘 3.5·여는 중 5·열림 6.5·닫는 중 8·끝 닫힘 9.5 s, back 은 +7 s)
- 판정 기준(실행기): 닫힘 대 열림 투영 상자 안 평균 화소 차이 > 10/255 면 움직임, 닫힘 대 끝 닫힘 ≤ 2/255 면 제자리 복귀
"""

from __future__ import annotations

from dataclasses import asdict

from lb_plan.opening_camera import FACES, opening_views

WARMUP_S = 3.0
CYCLE = (
    ("closed", 1.0, 0.0),
    ("opening", 2.0, None),
    ("open", 1.0, 1.0),
    ("closing", 2.0, None),
    ("closed_end", 1.0, 0.0),
)
CYCLE_S = sum(d for _, d, _ in CYCLE)
TOTAL_S = WARMUP_S + CYCLE_S * len(FACES)
MOVED_MIN = 10.0  # 0~255
RETURN_MAX = 2.0
TAG_PREFIX = "Space.Elem:"


def timeline() -> tuple[list, list, dict]:
    """(OpenAmount 키 [[s, 값]], 마커 [[이름, s]], 대표 프레임 {면: {구간: s}})"""
    keys, markers, frames = [], [["warmup", 0.0]], {}
    t = WARMUP_S
    for face in FACES:
        frames[face] = {}
        for name, dur, value in CYCLE:
            markers.append([f"{face}.{name}", t])
            frames[face][name] = t + dur / 2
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


def opening_plans(model, folder: str, fov: float = 90.0) -> dict:
    """개구부 id → 시퀀스 계획(카메라 두 면, 키, 마커, 대표 프레임, 판정 기준)"""
    keys, markers, frames = timeline()
    out = {}
    for oid, faces in opening_views(model, fov).items():
        out[oid] = {
            "sequence": f"{folder}/LS_{model.config.asset_name}_Bench_Open_{oid}",
            "target_tag": f"{TAG_PREFIX}{oid}",
            "total_s": TOTAL_S,
            "cut_s": {
                "open": [0.0, WARMUP_S + CYCLE_S],
                "back": [WARMUP_S + CYCLE_S, TOTAL_S],
            },
            "keys": keys,
            "markers": markers,
            "frames_s": frames,
            "moved_min": MOVED_MIN,
            "return_max": RETURN_MAX,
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
        }
    return out


def room_markers(ranges: dict) -> list:
    """회전 시퀀스 구간 범위 {이름: [시작, 끝]} → 마커 [[이름, 시작 s]](시작 순)"""
    return sorted(([name, r[0]] for name, r in ranges.items()), key=lambda m: m[1])
