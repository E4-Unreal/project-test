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


def _luma_grid(path: str | Path, y0: float, y1: float, step: int) -> list[list[float]]:
    """세로 y0~y1 비율 띠의 휘도 격자(step 픽셀마다 한 점)"""
    w, h, bpp, rows = decode_png(path)
    out = []
    for y in range(int(h * y0), max(int(h * y0) + 1, int(h * y1)), step):
        line = rows[y]
        out.append(
            [
                0.2126 * line[x * bpp]
                + 0.7152 * line[x * bpp + 1]
                + 0.0722 * line[x * bpp + 2]
                for x in range(0, w, step)
            ]
        )
    return out


def _box_blur(grid: list[list[float]], r: int) -> list[list[float]]:
    """적분 영상 상자 흐림(가장자리는 영상 안 칸만 평균)"""
    h, w = len(grid), len(grid[0])
    s = [[0.0] * (w + 1) for _ in range(h + 1)]
    for y in range(h):
        acc, row, above, cur = 0.0, grid[y], s[y], s[y + 1]
        for x in range(w):
            acc += row[x]
            cur[x + 1] = above[x + 1] + acc
    out = []
    for y in range(h):
        ya, yb = max(0, y - r), min(h, y + r + 1)
        line = []
        for x in range(w):
            xa, xb = max(0, x - r), min(w, x + r + 1)
            total = s[yb][xb] - s[ya][xb] - s[yb][xa] + s[ya][xa]
            line.append(total / ((yb - ya) * (xb - xa)))
        out.append(line)
    return out


BLOTCH_FINE_PX = 4  # 얼룩 지표 대역 통과: 이보다 작은 자글거림·가장자리 제외(픽셀 반경)
BLOTCH_COARSE_PX = 32  # 이보다 큰 완만한 밝기 변화 제외(픽셀 반경)


def band_blotch(path: str | Path, y0: float, y1: float, step: int = 2) -> float:
    """세로 y0~y1 띠의 얼룩 지표(0~255): 반경 4·32 픽셀 상자 흐림 두 장 차이의 평균 절대값.
    평평한 면은 0 에 가깝고 수십 픽셀 크기 반점이 있으면 커짐"""
    grid = _luma_grid(path, y0, y1, step)
    fine = _box_blur(grid, max(1, BLOTCH_FINE_PX // step))
    coarse = _box_blur(grid, max(1, BLOTCH_COARSE_PX // step))
    total = sum(abs(a - b) for fa, ca in zip(fine, coarse) for a, b in zip(fa, ca))
    return total / (len(grid) * len(grid[0]))


def settle_frame(series: list, floor: float = 0.0, frac: float = 0.9) -> int | None:
    """[(멈춘 뒤 프레임, 수렴 사진과의 차이)] → 노이즈 바닥 floor 를 뺀 첫 차이가 frac 만큼 줄어든 첫 프레임
    (못 미치면 None). 첫 차이가 바닥 이하면 첫 프레임"""
    if not series:
        return None
    d0 = series[0][1] - floor
    if d0 <= 0:
        return series[0][0]
    for frame, d in series:
        if d - floor <= d0 * (1.0 - frac):
            return frame
    return None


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
