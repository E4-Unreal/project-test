"""원본(m, y 북) ↔ 언리얼(cm, y 반전) 좌표 변환과 평면 회전"""

from __future__ import annotations

import math

EPS = 1e-6


def to_ue(x: float, y: float, z: float) -> tuple[float, float, float]:
    """원본 m → 언리얼 cm(y 반전)"""
    return (round(x * 100.0, 4), round(-y * 100.0, 4), round(z * 100.0, 4))


def ue_yaw(angle_deg: float) -> float:
    """원본 반시계 각 → 언리얼 yaw((-180, 180])"""
    yaw = -angle_deg
    while yaw <= -180.0:
        yaw += 360.0
    while yaw > 180.0:
        yaw -= 360.0
    return round(yaw + 0.0, 6)


def rotate(vec: tuple[float, float], angle_deg: float) -> tuple[float, float]:
    """평면 벡터 반시계 회전"""
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    return (vec[0] * c - vec[1] * s, vec[0] * s + vec[1] * c)
