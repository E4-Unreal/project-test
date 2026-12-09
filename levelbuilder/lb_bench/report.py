"""벤치 보고서(부작용: 파일): 판별 결과 → 화질 저하·가성비 지점·배율 적용 확인, 그래프, 비교 이미지.

- 화질은 정지 스크린샷(고정 카메라, TSR 수렴 뒤) 기준이라 그래프·판정에 '정지 화질 기준'이라 적고,
  멈춘 직후 0.5 s 묶음 FPS(회복 여부)를 판정 옆에 함께 냄
- 노이즈 바닥: 기준 판을 두 번 이상 돌린 사진끼리의 저하율(없으면 0, 경고)
- 가성비: 저하율 ≤ 노이즈 바닥 + tolerance(%p) 인 배율 중 FPS 최고
- 배율 적용 확인: 로그의 r.ScreenPercentage 는 명령 메아리일 뿐이라, 배율을 낮출수록 기본 패스·TSR GPU 시간이
  줄어드는지(노이즈 허용) 검사하고 어긋나면 경고
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from pathlib import Path

import numpy as np

from . import quality
from .config import Variant
from .runner import write_json_atomic

log = logging.getLogger("lb_bench")

BASE_PASSES = ("BasePass", "NaniteBasePass")
TSR_PASS = "TemporalSuperResolution"
LIGHT_PASSES = (
    "Lights",
    "MegaLights",
)  # MegaLights 를 켜면 조명 비용이 그 패스로 옮겨 감
OTHER_PASSES = ("ShadowDepths", "LumenReflections")
MONO_SLACK_MS = (
    0.05  # 단조 검사 최소 허용(ms): 노이즈 바닥이 0 이어도 이만큼은 흔들림으로 봄
)
TURN_SEGMENTS = ("level_turn", "up_turn", "down_turn")
QUALITY_BASIS = "정지 화질 기준(고정 카메라 스크린샷, TSR 수렴 뒤)"
FONT_FILES = ("malgun.ttf", "C:/Windows/Fonts/malgun.ttf", "NanumGothic.ttf")
TILE_W = 480


def _min_fps(bins: list[dict]) -> float | None:
    """0.5 s 묶음 FPS 최솟값(회전 중 가장 무거운 방향), 묶음이 없으면 None"""
    v = [b.get("fps") for b in bins if b.get("fps") is not None]
    return round(float(min(v)), 1) if v else None


def _mean(values: list[float]) -> float | None:
    v = [x for x in values if x is not None]
    return round(float(np.mean(v)), 2) if v else None


class BenchReport:
    """bench_runs.json 내용 + 계획 JSON → 판정·그림"""

    def __init__(self, runs: dict, plan: dict, reference: str, jobs: int = 4) -> None:
        self.data = runs
        self.plan = plan
        self.reference = reference
        self.jobs = max(1, jobs)
        self.cameras = {c["label"]: c for c in plan["cameras"]}
        self.rooms = sorted(plan["rooms"])
        self.order = [r for r in runs.get("order", runs["runs"]) if r in runs["runs"]]
        self.res_list = list(dict.fromkeys(runs["runs"][r]["res"] for r in self.order))
        self._luma: dict[str, np.ndarray] = {}
        self.results: dict = {}

    # --- 표 ---------------------------------------------------------------------------
    def _runs_for(self, res: str) -> list[dict]:
        return [
            self.data["runs"][r]
            for r in self.order
            if self.data["runs"][r]["res"] == res
        ]

    def _labels(self, room: str) -> list[str]:
        return [lb for lb, c in self.cameras.items() if c["room"] == room]

    def _luma_of(self, path: str) -> np.ndarray:
        if path not in self._luma:
            self._luma[path] = quality.load_luma(path)
        return self._luma[path]

    def _pair_metrics(self, ref: str, img: str) -> dict:
        a, b = self._luma_of(ref), self._luma_of(img)
        return {
            "loss_pct": round(quality.loss(a, b), 3),
            "psnr_db": round(quality.psnr(a, b), 2),
        }

    def _quality_rows(self) -> dict:
        """(해상도, 결과 키, 카메라) → 기준 대비 저하율·PSNR. 사진 읽기·SSIM 은 스레드 병렬"""
        jobs = []
        for res in self.res_list:
            runs = self._runs_for(res)
            ref = next((r for r in runs if r["key"] == self.reference), None)
            if ref is None:
                continue
            for run in runs:
                for label, row in run["static"].items():
                    a = ref["static"].get(label, {}).get("screenshot")
                    b = row.get("screenshot")
                    if a and b and run["key"] != self.reference:
                        jobs.append(((res, run["key"], label), a, b))
        # 같은 기준 사진을 여러 스레드가 동시에 읽지 않게 기준부터 순차로 읽어 둠
        for _, a, _ in jobs:
            self._luma_of(a)
        with ThreadPoolExecutor(max_workers=self.jobs) as ex:
            metrics = list(ex.map(lambda j: self._safe_pair(j[1], j[2]), jobs))
        return {key: m for (key, _, _), m in zip(jobs, metrics)}

    def _safe_pair(self, a: str, b: str) -> dict:
        try:
            return self._pair_metrics(a, b)
        except (ValueError, OSError) as e:
            return {"error": str(e)}

    def table(self) -> dict:
        """방 → 해상도 → 결과 키 → FPS(고정 카메라 평균)·시퀀스 FPS·저하율·패스·멈춘 직후 묶음"""
        q = self._quality_rows()
        out: dict = {}
        for room in self.rooms:
            labels = self._labels(room)
            for res in self.res_list:
                rows = {}
                for run in self._runs_for(res):
                    static = [run["static"].get(lb, {}) for lb in labels]
                    seq = run["sequence"].get(room, {}).get("segments", {})
                    cams = {}
                    for lb in labels:
                        m = q.get((res, run["key"], lb), {})
                        cams[lb] = {
                            "fps": run["static"].get(lb, {}).get("fps_mean"),
                            **m,
                        }
                    passes = {}
                    for name in (*BASE_PASSES, TSR_PASS, *LIGHT_PASSES, *OTHER_PASSES):
                        passes[name] = _mean(
                            [s.get("passes", {}).get(name) for s in static]
                        )
                    variant = Variant.parse(run["variant"])
                    rows[run["key"]] = {
                        "variant": run["variant"],
                        "screen_percentage": variant.screen_percentage,
                        "pure_sp": variant.is_pure_sp,
                        "fps": _mean([s.get("fps_mean") for s in static]),
                        "sequence_fps": _mean(
                            [seg.get("fps_mean") for seg in seq.values()]
                        ),
                        "loss_pct": None
                        if run["key"] == self.reference
                        else _mean([c.get("loss_pct") for c in cams.values()]),
                        "base_ms": round(sum(passes[n] or 0.0 for n in BASE_PASSES), 2)
                        if any(passes[n] is not None for n in BASE_PASSES)
                        else None,
                        "tsr_ms": passes[TSR_PASS],
                        "lights_ms": round(
                            sum(passes[n] or 0.0 for n in LIGHT_PASSES), 2
                        )
                        if any(passes[n] is not None for n in LIGHT_PASSES)
                        else None,
                        "megalights_ms": passes["MegaLights"],
                        "shadowdepths_ms": passes["ShadowDepths"],
                        "lumen_reflections_ms": passes["LumenReflections"],
                        "turn_min_fps": {
                            name: _min_fps(seq.get(name, {}).get("bins", []))
                            for name in TURN_SEGMENTS
                        },
                        "cameras": cams,
                    }
                    if run["key"] == self.reference:
                        rows[run["key"]]["loss_pct"] = 0.0
                out.setdefault(room, {})[res] = rows
        return out

    # --- 판정 -------------------------------------------------------------------------
    def _repeats(self, rows: dict) -> list[dict]:
        return [r for k, r in rows.items() if k.startswith(self.reference + "#")]

    def noise_floor(self, rows: dict) -> float | None:
        """기준 판 반복 사진의 저하율 최대(반복 없으면 None)"""
        vals = [r["loss_pct"] for r in self._repeats(rows) if r["loss_pct"] is not None]
        return max(vals) if vals else None

    def _curve(self, rows: dict) -> list[tuple[str, dict]]:
        """순수 spNN 판의 첫 실행만, 배율 큰 순(조합 판은 곡선에 넣지 않음)"""
        seen, out = set(), []
        for k, r in rows.items():
            sp = r["screen_percentage"]
            if not r.get("pure_sp") or sp in seen:
                continue
            seen.add(sp)
            out.append((k, r))
        return sorted(out, key=lambda kr: -kr[1]["screen_percentage"])

    def sweet_spot(self, tolerance: float) -> dict:
        """방 → 해상도 → 가성비 판(저하율 ≤ 노이즈 바닥 + tolerance 중 FPS 최고)"""
        out: dict = {}
        for room, by_res in self.results["table"].items():
            for res, rows in by_res.items():
                noise = self.noise_floor(rows)
                limit = (noise or 0.0) + tolerance
                ok = [
                    (k, r)
                    for k, r in self._curve(rows)
                    if r["loss_pct"] is not None
                    and r["fps"] is not None
                    and r["loss_pct"] <= limit
                ]
                pick = max(ok, key=lambda kr: kr[1]["fps"]) if ok else None
                ref = rows.get(self.reference, {})
                entry = {
                    "noise_floor_pct": noise,
                    "limit_pct": round(limit, 3),
                    "basis": QUALITY_BASIS,
                }
                if noise is None:
                    entry["warning"] = (
                        f"기준 판 {self.reference} 반복 없음: 노이즈 바닥 0 으로 판정"
                    )
                if pick:
                    k, r = pick
                    entry.update(
                        key=k,
                        screen_percentage=r["screen_percentage"],
                        fps=r["fps"],
                        loss_pct=r["loss_pct"],
                        fps_gain_pct=round((r["fps"] / ref["fps"] - 1) * 100, 1)
                        if ref.get("fps")
                        else None,
                        turn_min_fps=r["turn_min_fps"],
                    )
                else:
                    entry["key"] = None
                out.setdefault(room, {})[res] = entry
        return out

    def monotonic_warnings(self) -> list[str]:
        """배율을 낮췄는데 기본 패스·TSR GPU 시간이 노이즈보다 크게 늘면 경고(배율이 안 먹었을 수 있음)"""
        warns = []
        for room, by_res in self.results["table"].items():
            for res, rows in by_res.items():
                ref = rows.get(self.reference, {})
                curve = self._curve(rows)
                for metric in ("base_ms", "tsr_ms"):
                    noise = max(
                        [
                            abs((r.get(metric) or 0) - (ref.get(metric) or 0))
                            for r in self._repeats(rows)
                        ]
                        or [0.0]
                    )
                    slack = max(noise, MONO_SLACK_MS)
                    for (k1, r1), (k2, r2) in pairwise(curve):
                        a, b = r1.get(metric), r2.get(metric)
                        if a is None or b is None:
                            continue
                        if b > a + slack:
                            warns.append(
                                f"{room} {res} {metric}: {k1} {a} ms → {k2} {b} ms 증가"
                                f"(허용 {slack:.2f} ms), 배율 적용 확인 필요"
                            )
        return warns

    def pareto(self) -> dict:
        """방 → 해상도 → 앞선 판 키(더 빠르면서 화질도 나은 판이 없는 판, FPS 큰 순). 반복 실행은 뺌"""
        out: dict = {}
        for room, by_res in self.results["table"].items():
            for res, rows in by_res.items():
                pts = [
                    (k, r["fps"], r["loss_pct"])
                    for k, r in rows.items()
                    if "#" not in k
                    and r["fps"] is not None
                    and r["loss_pct"] is not None
                ]
                front = [
                    k
                    for k, f, q in pts
                    if not any(
                        f2 >= f and q2 <= q and (f2 > f or q2 < q) for _, f2, q2 in pts
                    )
                ]
                front.sort(key=lambda k: -rows[k]["fps"])
                out.setdefault(room, {})[res] = front
        return out

    def build(self, tolerance: float) -> dict:
        """표·노이즈·가성비·경고 계산(그림 없이)"""
        self.results = {
            "basis": QUALITY_BASIS,
            "reference": self.reference,
            "tolerance_pct": tolerance,
        }
        self.results["table"] = self.table()
        self.results["sweet_spot"] = self.sweet_spot(tolerance)
        self.results["warnings"] = self.monotonic_warnings()
        self.results["pareto"] = self.pareto()
        return self.results

    # --- 그림 -------------------------------------------------------------------------
    def graph(self, path: Path) -> Path:
        """방(열) × 해상도(행): 내부 해상도별 FPS(왼쪽 축)·화질 저하율(오른쪽 축), 판정 한계선·가성비 점"""
        plt = _pyplot()
        table, spots = self.results["table"], self.results["sweet_spot"]
        nr, nc = len(self.res_list), len(self.rooms)
        fig, axes = plt.subplots(nr, nc, figsize=(6.2 * nc, 4.2 * nr), squeeze=False)
        for i, res in enumerate(self.res_list):
            for j, room in enumerate(self.rooms):
                ax = axes[i][j]
                curve = self._curve(table[room][res])
                xs = [r["screen_percentage"] for _, r in curve]
                fps = [r["fps"] for _, r in curve]
                loss = [r["loss_pct"] for _, r in curve]
                ax.plot(xs, fps, "o-", color="#1f6feb", label="FPS(고정 카메라 평균)")
                ax.set_xlabel("내부 해상도 (%)")
                ax.set_ylabel("FPS (프레임/s)", color="#1f6feb")
                ax.invert_xaxis()
                ax.grid(alpha=0.3)
                ax2 = ax.twinx()
                ax2.plot(xs, loss, "s--", color="#d1242f", label="화질 저하율")
                ax2.set_ylabel("화질 저하율 (1-SSIM, %)", color="#d1242f")
                spot = spots[room][res]
                ax2.axhline(spot["limit_pct"], color="#d1242f", alpha=0.35, lw=1)
                ax2.text(
                    xs[0] if xs else 100,
                    spot["limit_pct"],
                    " 판정 한계",
                    color="#d1242f",
                    va="bottom",
                    fontsize=8,
                )
                if spot.get("key"):
                    ax.plot(
                        [spot["screen_percentage"]],
                        [spot["fps"]],
                        "*",
                        ms=16,
                        color="#2da44e",
                        label=f"가성비 sp{spot['screen_percentage']}",
                    )
                ax.set_title(f"{room} · {res}")
                lines = ax.get_legend_handles_labels()
                lines2 = ax2.get_legend_handles_labels()
                ax.legend(
                    lines[0] + lines2[0],
                    lines[1] + lines2[1],
                    fontsize=8,
                    loc="upper left",
                )
        fig.suptitle(f"내부 해상도별 FPS·화질 저하 — {QUALITY_BASIS}")
        fig.tight_layout()
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=110)
        plt.close(fig)
        return path

    def tradeoff(self, path: Path) -> Path:
        """방(열) × 해상도(행): 판마다 FPS(가로)·화질 저하율(세로) 점, 앞선 판(파레토)을 선으로 잇고 이름 표시"""
        plt = _pyplot()
        table, front = self.results["table"], self.results["pareto"]
        nr, nc = len(self.res_list), len(self.rooms)
        fig, axes = plt.subplots(nr, nc, figsize=(7.0 * nc, 5.0 * nr), squeeze=False)
        for i, res in enumerate(self.res_list):
            for j, room in enumerate(self.rooms):
                ax = axes[i][j]
                rows = table[room][res]
                best = front[room][res]
                for k, r in rows.items():
                    if "#" in k or r["fps"] is None or r["loss_pct"] is None:
                        continue
                    on = k in best
                    color = "#1f6feb" if r["pure_sp"] else "#d1242f"
                    ax.plot(
                        r["fps"],
                        r["loss_pct"],
                        "o",
                        color=color,
                        ms=7 if on else 4,
                        alpha=1.0 if on else 0.45,
                    )
                    if on or r["pure_sp"]:
                        ax.annotate(
                            k,
                            (r["fps"], r["loss_pct"]),
                            fontsize=7,
                            xytext=(4, 3),
                            textcoords="offset points",
                        )
                pts = sorted((rows[k]["fps"], rows[k]["loss_pct"]) for k in best)
                if pts:
                    ax.plot(
                        [p[0] for p in pts],
                        [p[1] for p in pts],
                        "-",
                        color="#2da44e",
                        lw=1,
                    )
                noise = self.noise_floor(rows)
                if noise is not None:
                    ax.axhline(noise, color="#888888", lw=0.8, ls=":")
                ax.set_xlabel("FPS (프레임/s, 고정 카메라 평균)")
                ax.set_ylabel("화질 저하율 (1-SSIM, %)")
                ax.set_title(
                    f"{room} · {res}  (파랑: 내부 해상도만, 빨강: 설정 포함, 초록 선: 앞선 판)"
                )
                ax.grid(alpha=0.3)
        fig.suptitle(f"판별 FPS 대 화질 저하 — {QUALITY_BASIS}, 점선은 노이즈 바닥")
        fig.tight_layout()
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=110)
        plt.close(fig)
        return path

    def compare_sheets(self, folder: Path) -> list[Path]:
        """방·해상도·카메라마다: 판별 전체 사진(축소)과 차이가 가장 큰 곳 1:1 확대, 아래에 FPS·저하율"""
        from PIL import Image, ImageDraw, ImageFont

        font = None
        for f in FONT_FILES:
            try:
                font = ImageFont.truetype(f, 18)
                break
            except OSError:
                continue
        font = font or ImageFont.load_default()
        out = []
        table = self.results["table"]
        for room in self.rooms:
            for res in self.res_list:
                runs = self._runs_for(res)
                rows = table[room][res]
                for label in self._labels(room):
                    items = []
                    seen = set()
                    for run in runs:
                        shot = run["static"].get(label, {}).get("screenshot")
                        if not shot or run["variant"] in seen:
                            continue
                        seen.add(run["variant"])
                        items.append((run["key"], shot))
                    if not items:
                        continue
                    imgs = [Image.open(p).convert("RGB") for _, p in items]
                    w, h = imgs[0].size
                    th = round(h * TILE_W / w)
                    cw, ch = min(TILE_W, w), min(th, h)
                    # 확대 위치: 기준과 저하율이 가장 큰 판의 차이가 큰 곳(조합 판이 뒤에 붙어도 기준이 안 바뀜)
                    losses = [
                        rows.get(k, {})
                        .get("cameras", {})
                        .get(label, {})
                        .get("loss_pct")
                        or 0.0
                        for k, _ in items
                    ]
                    worst = max(range(len(items)), key=lambda n: losses[n])
                    box = self._crop_box(
                        np.asarray(imgs[0]), np.asarray(imgs[worst]), cw, ch
                    )
                    cols = min(5, len(items))
                    nrow = -(-len(items) // cols)
                    cell_h = th + ch + 28
                    sheet = Image.new(
                        "RGB", (cols * (TILE_W + 8), nrow * (cell_h + 8)), "white"
                    )
                    draw = ImageDraw.Draw(sheet)
                    for n, ((key, _), im) in enumerate(zip(items, imgs)):
                        x, y = (n % cols) * (TILE_W + 8), (n // cols) * (cell_h + 8)
                        sheet.paste(im.resize((TILE_W, th)), (x, y))
                        sheet.paste(im.crop(box), (x, y + th))
                        r = rows.get(key, {})
                        c = r.get("cameras", {}).get(label, {})
                        loss = (
                            "기준"
                            if key == self.reference
                            else f"저하 {c.get('loss_pct', '-')} %"
                        )
                        draw.text(
                            (x + 4, y + th + ch + 3),
                            f"{key} · {c.get('fps', '-')} FPS · {loss}",
                            fill="black",
                            font=font,
                        )
                    for im in imgs:
                        im.close()
                    cam = label[len(room) + 1 :]
                    path = folder / f"bench_compare_{room}_{res}_{cam}.png"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    sheet.save(path)
                    out.append(path)
        return out

    @staticmethod
    def _crop_box(
        ref: np.ndarray, worst: np.ndarray, cw: int, ch: int
    ) -> tuple[int, int, int, int]:
        """기준과 가장 나쁜 판의 차이가 가장 큰 cw×ch 창(1:1 확대 위치). 같은 사진이면 가운데"""
        a, b = ref.astype(np.float32), worst.astype(np.float32)
        h, w = a.shape[:2]
        d = np.abs(a - b).mean(axis=2) if a.shape == b.shape else None
        if d is None or not d.any():
            x0, y0 = (w - cw) // 2, (h - ch) // 2
            return (x0, y0, x0 + cw, y0 + ch)
        s = np.pad(d, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        step = 16
        best, pos = -1.0, (0, 0)
        for y0 in range(0, h - ch + 1, step):
            for x0 in range(0, w - cw + 1, step):
                v = s[y0 + ch, x0 + cw] - s[y0, x0 + cw] - s[y0 + ch, x0] + s[y0, x0]
                if v > best:
                    best, pos = v, (x0, y0)
        return (pos[0], pos[1], pos[0] + cw, pos[1] + ch)

    def write(self, folder: Path, tolerance: float) -> dict:
        """판정 JSON·그래프·비교 이미지를 folder 에 씀 → 요약"""
        self.build(tolerance)
        q_path = folder / "bench_quality.json"
        write_json_atomic(q_path, self.results)
        graph = self.graph(folder / "bench_quality.png")
        tradeoff = self.tradeoff(folder / "bench_tradeoff.png")
        sheets = self.compare_sheets(folder)
        for w in self.results["warnings"]:
            log.warning("배율 적용 확인: %s", w)
        return {
            "quality": str(q_path),
            "graph": str(graph),
            "tradeoff": str(tradeoff),
            "pareto": self.results["pareto"],
            "sheets": [str(p) for p in sheets],
            "sweet_spot": self.results["sweet_spot"],
            "warnings": self.results["warnings"],
        }


def _pyplot():
    """matplotlib(Agg, 한글 글꼴) pyplot"""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    names = {f.name for f in font_manager.fontManager.ttflist}
    for fam in ("Malgun Gothic", "NanumGothic", "AppleGothic"):
        if fam in names:
            plt.rcParams["font.family"] = fam
            break
    plt.rcParams["axes.unicode_minus"] = False
    return plt
