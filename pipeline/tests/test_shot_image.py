"""shot_image 테스트: PNG 필터 5종 복원, 위쪽 띠 휘도, 두 장 평균 절대 차이"""

import importlib.util
import struct
import zlib
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "shot_image", Path(__file__).resolve().parents[1] / "unreal" / "shot_image.py"
)
shot_image = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(shot_image)


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _write_png(
    path: Path, rows: list[list[tuple[int, ...]]], filters: list[int]
) -> Path:
    """행별 필터를 지정해 8비트 PNG 작성(RGB 면 color 2, RGBA 면 6)"""
    bpp = len(rows[0][0])
    w, h = len(rows[0]), len(rows)
    raw = bytearray()
    prev = bytes(w * bpp)
    for y, row in enumerate(rows):
        line = bytes(v for px in row for v in px)
        f = filters[y % len(filters)]
        out = bytearray()
        for i, x in enumerate(line):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            pred = (0, a, b, (a + b) // 2, _paeth(a, b, c))[f]
            out.append((x - pred) & 255)
        raw += bytes([f]) + out
        prev = line

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body))
            + kind
            + body
            + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2 if bpp == 3 else 6, 0, 0, 0)
    path.write_bytes(
        shot_image.PNG_SIG
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw)))
        + chunk(b"IEND", b"")
    )
    return path


def _gradient(w, h, bpp=3):
    return [
        [tuple((x * 37 + y * 11 + k * 5) % 256 for k in range(bpp)) for x in range(w)]
        for y in range(h)
    ]


@pytest.mark.parametrize("bpp", [3, 4])
def test_decode_all_filters(tmp_path, bpp):
    rows = _gradient(7, 10, bpp)
    path = _write_png(tmp_path / "a.png", rows, [0, 1, 2, 3, 4])
    w, h, got_bpp, lines = shot_image.decode_png(path)
    assert (w, h, got_bpp) == (7, 10, bpp)
    assert [list(line) for line in lines] == [
        [v for px in row for v in px] for row in rows
    ]


def test_band_luma_reads_top_rows_only(tmp_path):
    rows = [[(255, 255, 255)] * 8] * 2 + [[(0, 0, 0)] * 8] * 8
    path = _write_png(tmp_path / "b.png", rows, [4])
    assert shot_image.band_luma(path, 0.2, step=1) == pytest.approx(255.0)
    assert shot_image.band_luma(path, 1.0, step=1) == pytest.approx(51.0)


def test_mean_abs_diff(tmp_path):
    a = _write_png(tmp_path / "a.png", [[(10, 20, 30)] * 4] * 4, [1])
    b = _write_png(tmp_path / "b.png", [[(13, 20, 24)] * 4] * 4, [2])
    assert shot_image.mean_abs_diff(a, a, step=1) == 0
    assert shot_image.mean_abs_diff(a, b, step=1) == pytest.approx(3.0)


def test_mean_abs_diff_rejects_size_mismatch(tmp_path):
    a = _write_png(tmp_path / "a.png", [[(0, 0, 0)] * 4] * 4, [0])
    b = _write_png(tmp_path / "b.png", [[(0, 0, 0)] * 5] * 4, [0])
    with pytest.raises(ValueError, match="크기 다름"):
        shot_image.mean_abs_diff(a, b)


def test_rejects_non_png(tmp_path):
    p = tmp_path / "x.png"
    p.write_bytes(b"not a png")
    with pytest.raises(ValueError, match="머리 아님"):
        shot_image.decode_png(p)


def test_toggle_pairs_nested_hide_only():
    views = [
        ("top", ("top",), ("ceiling",)),
        ("top_bare", ("top",), ("ceiling", "ceiling_devices")),
        ("top_closed", ("top",), ()),
        ("R02", ("view", 1), ()),
    ]
    got = sorted(shot_image.toggle_pairs(views))
    assert got == [
        ("top", "top_closed", ("ceiling",)),
        ("top_bare", "top", ("ceiling_devices",)),
        ("top_bare", "top_closed", ("ceiling", "ceiling_devices")),
    ]


def test_toggle_min():
    assert shot_image.toggle_min(("ceiling",), 1.0) == shot_image.TOGGLE_CEILING_MIN
    assert shot_image.toggle_min(("ceiling_devices",), 0.4) == pytest.approx(1.2)
    assert shot_image.toggle_min(("ceiling_devices",), 0.0) == shot_image.TOGGLE_FLOOR
