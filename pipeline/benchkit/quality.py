"""화질 지표(numpy 벡터 연산): 기준 사진 대비 SSIM·PSNR·저하율.

- 휘도(BT.601)로 비교, SSIM 은 7×7 균등 창(적분 영상으로 창 합) + 표준 상수 K1 0.01·K2 0.03
- 저하율 loss = (1 - SSIM) × 100(%): 가성비 판정의 화질 축
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

WIN = 7
L = 255.0
C1 = (0.01 * L) ** 2
C2 = (0.03 * L) ** 2


def load_luma(path: Path | str) -> np.ndarray:
    """PNG → 휘도 float64 배열(0~255)"""
    from PIL import Image

    with Image.open(path) as im:
        rgb = np.asarray(im.convert("RGB"), dtype=np.float64)
    return rgb @ np.array([0.299, 0.587, 0.114])


def _box_mean(x: np.ndarray, w: int) -> np.ndarray:
    """w×w 창 평균(창이 다 들어가는 위치만, 출력 크기 (H-w+1, W-w+1))"""
    s = np.pad(x, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    return (s[w:, w:] - s[:-w, w:] - s[w:, :-w] + s[:-w, :-w]) / (w * w)


def _check(a: np.ndarray, b: np.ndarray) -> None:
    if a.shape != b.shape:
        raise ValueError(f"화질 비교 실패: 크기 다름 {a.shape} 대 {b.shape}")
    if min(a.shape) < WIN:
        raise ValueError(f"화질 비교 실패: 사진이 창({WIN})보다 작음 {a.shape}")


def ssim(a: np.ndarray, b: np.ndarray) -> float:
    """평균 SSIM(1 이면 같음)"""
    _check(a, b)
    mu_a, mu_b = _box_mean(a, WIN), _box_mean(b, WIN)
    n = WIN * WIN
    cov = n / (n - 1)  # 표본 분산(skimage 기본과 같게)
    va = (_box_mean(a * a, WIN) - mu_a**2) * cov
    vb = (_box_mean(b * b, WIN) - mu_b**2) * cov
    vab = (_box_mean(a * b, WIN) - mu_a * mu_b) * cov
    num = (2 * mu_a * mu_b + C1) * (2 * vab + C2)
    den = (mu_a**2 + mu_b**2 + C1) * (va + vb + C2)
    return float((num / den).mean())


def psnr(a: np.ndarray, b: np.ndarray) -> float:
    """PSNR(dB). 같으면 inf"""
    _check(a, b)
    mse = float(((a - b) ** 2).mean())
    return float("inf") if mse == 0 else 10.0 * np.log10(L * L / mse)


def loss(ref: np.ndarray, img: np.ndarray) -> float:
    """화질 저하율(%) = (1 - SSIM) × 100"""
    return (1.0 - ssim(ref, img)) * 100.0
