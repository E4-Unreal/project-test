"""CSV 프로파일러 출력 해석(순수): 한 번 파싱해 열 이름 → 인덱스 표로 숫자 열을 꺼냄.

- 끝에 [HasHeaderRowAtEnd] 가 있으면 그 앞 줄이 완전한 머리(기록 중 늘어난 열 포함)
- 프레임 시각은 기록 시작부터 FrameTime 누적(플러그인이 시퀀스 재생과 함께 기록 시작)
"""

from __future__ import annotations

import csv
import io

import numpy as np

SKIP_SEGMENTS = ("warmup",)  # 통계에서 뺄 구간
BIN_S = 0.5  # 회전·멈춤 구간을 나눠 보는 묶음 길이(s)
BIN_SEGMENTS = ("front_turn", "front_settle", "lookup_turn", "lookup_settle")
# 관심 GPU 패스: 조명·그림자·Lumen·TSR·MegaLights, 그리고 배율 적용 확인용 기본 패스
PASS_PREFIXES = (
    "Lights",
    "ShadowDepths",
    "Lumen",
    "TemporalSuperResolution",
    "BasePass",
    "NaniteBasePass",
    "MegaLights",  # 켜면 조명 비용이 Lights 에서 이 패스로 옮겨 감
)
END_SLACK_S = 0.5  # CSV 가 시퀀스 끝보다 이만큼 짧아도 허용(플러그인 정지 시점 오차)


def _p95(v: np.ndarray) -> float:
    s = np.sort(v)
    return float(s[min(len(s) - 1, round(0.95 * (len(s) - 1)))])


def _stats(v: np.ndarray) -> dict:
    return {
        "mean": round(float(v.mean()), 2),
        "p95": round(_p95(v), 2),
        "max": round(float(v.max()), 2),
    }


class CsvProfile:
    """CSV 한 장: 머리와 프레임 줄(문자열), 숫자 열은 처음 쓸 때 한 번 변환"""

    def __init__(self, header: list[str], rows: list[list[str]]) -> None:
        self.header = header
        self.rows = rows
        self.col = {name: i for i, name in enumerate(header)}
        self._cache: dict[str, np.ndarray] = {}

    @staticmethod
    def parse(text: str) -> CsvProfile:
        """CSV 본문 → CsvProfile. 빈 파일이면 ValueError"""
        rows = [r for r in csv.reader(io.StringIO(text)) if r]
        if not rows:
            raise ValueError("CSV 읽기 실패: 빈 파일")
        if rows[-1][0] == "[HasHeaderRowAtEnd]":
            return CsvProfile(rows[-2], rows[1:-2])
        return CsvProfile(rows[0], rows[1:])

    def column(self, name: str) -> np.ndarray:
        """열 하나(프레임 수 길이, 빈 칸은 NaN). 없는 열이면 전부 NaN"""
        if name not in self._cache:
            i = self.col.get(name)
            out = np.full(len(self.rows), np.nan)
            if i is not None:
                for k, r in enumerate(self.rows):
                    if i < len(r) and r[i] != "":
                        out[k] = float(r[i])
            self._cache[name] = out
        return self._cache[name]

    def pass_names(self) -> list[str]:
        """관심 GPU 패스 열 이름(GPU/ 뗌)"""
        return [
            n[4:]
            for n in self.header
            if n.startswith("GPU/") and n[4:].startswith(PASS_PREFIXES)
        ]

    def _summary(self, mask: np.ndarray) -> dict:
        row: dict = {"frames": int(mask.sum())}
        for stat in ("FrameTime", "GPUTime"):
            v = self.column(stat)[mask]
            v = v[~np.isnan(v)]
            if v.size:
                row[stat] = _stats(v)
        if "FrameTime" in row:
            row["fps_mean"] = round(1000.0 / row["FrameTime"]["mean"], 1)
            row["fps_min"] = round(1000.0 / row["FrameTime"]["max"], 1)
        row["passes"] = self._passes(mask)
        return row

    def _passes(self, mask: np.ndarray) -> dict:
        out = {}
        for name in self.pass_names():
            v = self.column("GPU/" + name)[mask]
            v = v[~np.isnan(v)]
            if v.size:
                out[name] = round(float(v.mean()), 2)
        return out

    def summary(self) -> dict:
        """프레임 전체: 프레임·GPU 시간 평균·p95·최대, 평균·최저 FPS, 관심 GPU 패스 평균"""
        return self._summary(np.ones(len(self.rows), dtype=bool))

    def times(self) -> np.ndarray:
        """프레임 끝 시각(s, FrameTime 누적). FrameTime 없으면 ValueError"""
        if "FrameTime" not in self.col:
            raise ValueError("CSV 읽기 실패: FrameTime 열 없음")
        ft = np.nan_to_num(self.column("FrameTime"), nan=0.0)
        return np.cumsum(ft) / 1000.0

    def bins(self, span: tuple[float, float], step: float = BIN_S) -> list[dict]:
        """구간을 step 초 묶음으로 나눈 FPS·GPU 패스(멈춘 뒤 회복 확인용)"""
        t = self.times()
        a, b = span
        out = []
        k = a
        while k < b - 1e-9:
            mask = (t >= k) & (t < min(k + step, b))
            if mask.any():
                s = self._summary(mask)
                out.append(
                    {
                        "t": round(k - a, 2),
                        "fps": s.get("fps_mean"),
                        "passes": s["passes"],
                    }
                )
            k += step
        return out

    def segments(self, spans: dict) -> dict:
        """구간(시퀀스 시간 s)별 요약, 회전·멈춤 구간은 묶음도. 기록이 시퀀스보다 짧으면 ValueError"""
        t = self.times()
        end = max(b for _, b in spans.values())
        last = float(t[-1]) if t.size else 0.0
        if last < end - END_SLACK_S:
            raise ValueError(f"CSV 읽기 실패: 기록 {last:.1f}s < 시퀀스 {end:.1f}s")
        out = {}
        for name, (a, b) in spans.items():
            if name in SKIP_SEGMENTS:
                continue
            row = self._summary((t >= a) & (t < b))
            if name in BIN_SEGMENTS:
                row["bins"] = self.bins((a, b))
            out[name] = row
        return out


def match_outputs(names: list[str], keys: list[str], tag: str) -> dict:
    """플러그인 출력 파일 이름 → 키(방 또는 카메라). 이름에 '_<tag>' 가 있고 끝이 '_<키>' 인 것, 키마다 하나"""

    def base(n: str) -> str:
        # 이름 앞부분에 엔진 버전("5.7")이 있어 첫 '.' 로 자르면 안 됨: 알려진 확장자만 뗌
        for ext in (".csv.bin", ".csv"):
            if n.endswith(ext):
                return n[: -len(ext)]
        return n

    out = {}
    for key in keys:
        hits = [n for n in names if f"_{tag}" in n and base(n).endswith(f"_{key}")]
        if len(hits) > 1:
            raise ValueError(f"출력 파일 여러 개({key}): {hits}")
        if hits:
            out[key] = hits[0]
    return out
