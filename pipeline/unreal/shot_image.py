"""촬영 PNG 지표(표준 라이브러리만, 에디터 밖 pytest 에서도 읽음): 위쪽 띠 평균 휘도, 두 장의 평균 절대 차이.

- 8비트 RGB/RGBA, 비월 주사 아닌 PNG 만(언리얼 고해상도 스크린샷 형식)
- 픽셀은 `step` 칸마다 표본(1920×1080 전체를 순수 파이썬으로 도는 비용 줄임)
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def decode_png(
    path: str | Path, max_rows: int | None = None
) -> tuple[int, int, int, list[bytearray]]:
    """PNG → (너비, 높이, 픽셀당 바이트, 필터 푼 행 목록). max_rows 면 위에서 그만큼만"""
    data = Path(path).read_bytes()
    if data[:8] != PNG_SIG:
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
    n = h if max_rows is None else min(h, max_rows)
    prev = bytearray(stride)
    rows = []
    for y in range(n):
        ftype = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)])
        if ftype == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif ftype == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + (a + prev[i]) // 2) & 255
        elif ftype == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                c = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(a, prev[i], c)) & 255
        elif ftype != 0:
            raise ValueError(f"PNG 읽기 실패: 필터 {ftype} ({path})")
        rows.append(line)
        prev = line
    return w, h, bpp, rows


def band_luma(path: str | Path, band: float, step: int = 4) -> float:
    """위쪽 band 비율 행의 평균 휘도(Rec.709, 0~255)"""
    with open(path, "rb") as f:
        head = f.read(24)  # 서명 8 + 길이·종류 8 + IHDR 너비·높이 8
    if head[:8] != PNG_SIG:
        raise ValueError(f"PNG 읽기 실패: 머리 아님 ({path})")
    h = struct.unpack(">I", head[20:24])[0]
    rows_n = max(1, int(h * band))
    _, _, bpp, rows = decode_png(path, max_rows=rows_n)
    total, count = 0.0, 0
    for line in rows:
        for x in range(0, len(line) - bpp + 1, bpp * step):
            total += 0.2126 * line[x] + 0.7152 * line[x + 1] + 0.0722 * line[x + 2]
            count += 1
    return total / count


def mean_abs_diff(a: str | Path, b: str | Path, step: int = 4) -> float:
    """두 PNG 의 RGB 평균 절대 차이(0~255). 크기가 다르면 오류"""
    wa, ha, bpa, ra = decode_png(a)
    wb, hb, bpb, rb = decode_png(b)
    if (wa, ha) != (wb, hb):
        raise ValueError(f"PNG 비교 실패: 크기 다름 {wa}x{ha} ≠ {wb}x{hb}")
    total, count = 0, 0
    for y in range(0, ha, step):
        la, lb = ra[y], rb[y]
        for x in range(0, wa, step):
            ia, ib = x * bpa, x * bpb
            total += (
                abs(la[ia] - lb[ib])
                + abs(la[ia + 1] - lb[ib + 1])
                + abs(la[ia + 2] - lb[ib + 2])
            )
            count += 3
    return total / count


TOGGLE_CEILING_MIN = (
    10.0  # 0~255, 천장 숨김 여부만 다른 위 시점 두 장의 최소 차이(가정, 실측 뒤 확정)
)
TOGGLE_NOISE_MULT = (
    3.0  # 그 밖의 그룹 차이는 같은 설정 두 장 차이(노이즈 바닥)의 이 배수 이상
)
TOGGLE_FLOOR = 0.5  # 노이즈가 0 이어도 요구하는 최소 차이


def toggle_pairs(views: list) -> list:
    """[(이름, 시점 키, 숨김 그룹)] → 같은 시점에서 숨김이 포함 관계로만 다른 쌍 [(더 숨긴 것, 덜 숨긴 것, 차이 그룹)]"""
    out = []
    for a_name, a_pose, a_hide in views:
        for b_name, b_pose, b_hide in views:
            if a_pose == b_pose and set(a_hide) > set(b_hide):
                out.append((a_name, b_name, tuple(sorted(set(a_hide) - set(b_hide)))))
    return out


def toggle_min(diff_groups: tuple, noise: float) -> float:
    """숨김 차이 그룹·노이즈 바닥 → 요구 최소 평균 절대 차이"""
    need = max(TOGGLE_FLOOR, TOGGLE_NOISE_MULT * noise)
    if "ceiling" in diff_groups:
        need = max(need, TOGGLE_CEILING_MIN)
    return need
