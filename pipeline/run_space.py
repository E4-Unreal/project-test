#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["psutil>=5.9", "pillow>=10"]
# ///
"""공간 하나를 블렌더·언리얼 단계로 실행(창 없이), 단계별 결과 JSON 의 ok·nonce 로 판정.

단계: setup(PyYAML 설치) · parts(블렌더 부품) · level(언리얼 임포트·배치) · check(언리얼 검사) · capture(촬영) · all
- ghost: 카메라 이동 잔상 진단 촬영(all 에 들지 않음, 결과 results/ghost.json)
- perf: 게임 모드(-game, 기본 맵·PlayerStart 시점) 프레임·GPU 시간 측정, 판마다 새 프로세스(all 에 들지 않음,
  결과 results/perf.json). 렌더 설정은 그 실행에만 주고 프로젝트 파일은 바꾸지 않음
- 입력: spaces/<id>/{floorplan,scene,expect}.yaml, 생성물: build/<id>/(parts.blend, fbx/, results/, shots/, logs/)
- 에디터·블렌더 종료 코드는 판정에 쓰지 않음(언리얼 139 등). 단계 시작 전 결과 JSON 삭제, nonce 대조
- 언리얼 단계는 에디터 로그의 재질 사용 플래그(bUsedWith…) 경고가 1건이라도 있으면 실패, 그 밖의 Warning·Error 줄 수는 요약
- 증분 실행 없음(사용자 결정: 최적화는 나중)
"""

from __future__ import annotations

import argparse
import csv
import glob
import io
import json
import logging
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

PIPELINE = Path(__file__).resolve().parent
REPO = PIPELINE.parent
PYLIB = PIPELINE / ".pylib"
PYYAML = "pyyaml==6.0.3"
STEPS = ("parts", "level", "check", "capture")
# 단계 → (에디터 스크립트, 결과 파일 이름)
UE_STEPS = {
    "level": ("ue_build_level.py", "level"),
    "check": ("ue_check_level.py", "check"),
    "capture": ("ue_capture.py", "capture"),
    "ghost": ("ue_capture.py", "ghost"),
    "bench": ("ue_bench_sequence.py", "bench"),
}
BLENDER_GLOBS = ("C:/Program Files/Blender Foundation/Blender */blender.exe",)
EDITOR_GLOBS = (
    "C:/Program Files/Epic Games/UE_*/Engine/Binaries/Win64/UnrealEditor.exe",
)
CREATE_NO_WINDOW = 0x08000000
# perf 비교 판: ini = 시작 때만 바뀌는 설정(-ini:Engine:[섹션]:키=값), cmds = 시작 뒤 콘솔 명령
PERF_RENDER_SECTION = "/Script/Engine.RendererSettings"
PERF_VARIANTS = {
    "current": {"ini": {}, "cmds": []},
    "rt_off": {
        "ini": {"r.RayTracing": "False"},
        "cmds": [],
    },  # 레이 트레이싱 장면 안 만듦
    "vsm_off": {
        "ini": {},
        "cmds": ["r.Shadow.Virtual.Enable 0"],
    },  # 진단: 가상 그림자 맵 비용
    "shadows_off": {"ini": {}, "cmds": ["r.ShadowQuality 0"]},  # 진단: 그림자 전체 비용
    "sp67": {
        "ini": {},
        "cmds": ["r.ScreenPercentage 67"],
    },  # 내부 해상도 67 %(TSR 업스케일)
    "sp75": {"ini": {}, "cmds": ["r.ScreenPercentage 75"]},
    # 로컬 조명(RectLight) 가상 그림자 맵 부드러운 그림자 광선 수 줄임(이 프로젝트 Epic 값: 광선 8·광선당 표본 4)
    "smrt_low": {
        "ini": {},
        "cmds": [
            "r.Shadow.Virtual.SMRT.RayCountLocal 3",
            "r.Shadow.Virtual.SMRT.SamplesPerRayLocal 4",
        ],
    },
    "lumen_off": {
        "ini": {},
        "cmds": ["r.DynamicGlobalIlluminationMethod 0"],
    },  # 진단 전용
}
PERF_DEFAULT = (
    "current",
    "rt_off",
    "vsm_off",
    "shadows_off",
    "sp67",
    "lumen_off",
    "current",
)
PERF_FRAMES = 900  # CSV 기록 프레임(맵 로드 직후부터)
PERF_SKIP = 300  # 그중 앞쪽 예열(셰이더·Lumen 수렴) 버림
PERF_RES = (1280, 720)
PERF_TIMES = (
    "FrameTime",
    "GameThreadTime",
    "RenderThreadTime",
    "RHIThreadTime",
    "GPUTime",
)
# 재질 사용 플래그 빠짐 경고: "MapCheck: Warning: … 머티리얼에 bUsedWithNanite 사용 플래그가 빠져 있었습니다"
# (에디터 언어에 따라 문구 다름). 같은 이름이 든 "LogMaterial: Display: … needed to have new flag set" 은
# 플래그를 켤 때(스크립트의 set_material_usage 포함) 늘 나오는 안내라 세지 않음
USAGE_FLAG_RE = re.compile(r"(?<!\w)bUsedWith\w+")
USAGE_FLAG_WORDS = ("flag", "플래그")

log = logging.getLogger("run_space")


class StepError(RuntimeError):
    """단계 실행 실패(결과에 남길 원인 포함)"""


# --- 순수 함수 ------------------------------------------------------------------------
def steps_for(command: str) -> list[str]:
    """하위 명령 → 실행할 단계 목록"""
    if command == "all":
        return list(STEPS)
    return [command]


def perf_variants(text: str) -> list[str]:
    """'current,rt_off'(빈 값이면 기본) → 판 이름 목록. 같은 판을 다시 적으면 흔들림 측정용으로 한 번 더"""
    names = [v.strip() for v in text.split(",") if v.strip()] or list(PERF_DEFAULT)
    unknown = sorted(set(names) - set(PERF_VARIANTS))
    if unknown:
        raise StepError(
            f"perf 판 읽기 실패: 모르는 판 {unknown}(허용 {list(PERF_VARIANTS)})"
        )
    return names


def run_keys(names: list[str]) -> list[str]:
    """반복된 판 이름에 #2, #3 을 붙인 결과 키"""
    seen: dict[str, int] = {}
    out = []
    for n in names:
        seen[n] = seen.get(n, 0) + 1
        out.append(n if seen[n] == 1 else f"{n}#{seen[n]}")
    return out


def _p95(values: list[float]) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, round(0.95 * (len(s) - 1)))]


def parse_csv_profile(text: str, skip: int) -> dict:
    """CSV 프로파일러 출력 → 앞 skip 프레임을 뺀 시간(ms) 평균·p95, GPU 패스 평균 상위 10.
    끝에 [HasHeaderRowAtEnd] 가 있으면 그 앞 줄이 완전한 머리(기록 중 늘어난 열 포함)"""
    header, data = _csv_rows(text)
    data = data[skip:]
    if not data:
        raise ValueError(f"CSV 읽기 실패: 예열 {skip} 프레임 뒤 남은 프레임 없음")
    col = {name: i for i, name in enumerate(header)}

    def series(name: str) -> list[float]:
        i = col.get(name)
        if i is None:
            return []
        return [float(r[i]) for r in data if i < len(r) and r[i] != ""]

    out: dict = {"frames": len(data)}
    for name in PERF_TIMES:
        v = series(name)
        if v:
            out[name] = {"mean": round(sum(v) / len(v), 2), "p95": round(_p95(v), 2)}
    if "FrameTime" in out:
        out["fps"] = round(1000.0 / out["FrameTime"]["mean"], 1)
    passes = []
    for name in header:
        if name.startswith("GPU/") and name != "GPU/Total":
            v = series(name)
            if v:
                passes.append((round(sum(v) / len(v), 2), name[4:]))
    out["gpu_passes"] = [
        {"pass": n, "ms": m} for m, n in sorted(passes, reverse=True)[:10]
    ]
    return out


def perf_command(
    editor: Path,
    project: Path,
    variant: str,
    res: tuple[int, int] = PERF_RES,
    windowed: bool = False,
) -> list[str]:
    """게임 모드 측정 명령. CSV 기록은 맵 로드 뒤 콘솔로 시작
    (명령줄 -csvCaptureFrames 는 RHI 초기화 전에 레이 트레이싱 확인을 불러 UE 5.7 어서션 실패).
    windowed 면 실제 게임 창(화면 표시 비용 포함), 아니면 오프스크린"""
    v = PERF_VARIANTS[variant]
    cmds = ["r.VSync 0", "t.MaxFPS 0", "r.GPUCsvStatsEnabled 1", *v["cmds"]]
    cmds.append(f"csvprofile frames={PERF_FRAMES}")
    cmd = [
        str(editor),
        str(project),
        "-game",
        "-windowed" if windowed else "-RenderOffscreen",
        "-unattended",
        "-nosound",
        f"-ResX={res[0]}",
        f"-ResY={res[1]}",
        "-ExecCmds=" + ",".join(cmds),
    ]
    if windowed:
        cmd.append("-ForceRes")
    for key, value in v["ini"].items():
        cmd.append(f"-ini:Engine:[{PERF_RENDER_SECTION}]:{key}={value}")
    return cmd


BENCH_VARIANTS = ("current", "sp75", "sp67", "smrt_low")
BENCH_RES = "1920x1080,1280x720"
BENCH_CSV_FRAMES = (
    2400  # 시퀀스 전체(약 33 s)를 덮는 기록 프레임 상한(빠른 판 약 70 FPS 기준)
)
BENCH_SKIP_SEGMENTS = ("warmup",)  # 통계·사진에서 뺄 구간


def parse_res_list(text: str) -> list[tuple[int, int]]:
    """'1920x1080,1280x720' → [(1920, 1080), (1280, 720)]"""
    out = []
    for part in text.split(","):
        m = re.fullmatch(r"\s*(\d+)x(\d+)\s*", part)
        if not m:
            raise StepError(f"해상도 읽기 실패: {part!r}(예: 1920x1080)")
        out.append((int(m.group(1)), int(m.group(2))))
    return out


def bench_command(
    exe: Path, project: Path, bench: dict, res: tuple[int, int], variant: str
) -> list[str]:
    """벤치 맵을 실제 게임 창으로 열기(시퀀스 자동 재생), CSV 프로파일은 맵 로드 직후 시작.
    화면 메시지는 끔(CSV 프로파일러 글자가 화면에 찍힘)"""
    v = PERF_VARIANTS[variant]
    cmds = [
        "r.VSync 0",
        "t.MaxFPS 0",
        "DisableAllScreenMessages",
        "r.GPUCsvStatsEnabled 1",
        *v["cmds"],
        f"csvprofile frames={BENCH_CSV_FRAMES}",
    ]
    cmd = [
        str(exe),
        str(project),
        bench["map"],
        "-game",
        "-windowed",
        "-unattended",
        "-nosound",
        "-NoLoadingScreen",
        f"-ResX={res[0]}",
        f"-ResY={res[1]}",
        "-ForceRes",
        "-ExecCmds=" + ",".join(cmds),
    ]
    for key, value in v["ini"].items():
        cmd.append(f"-ini:Engine:[{PERF_RENDER_SECTION}]:{key}={value}")
    return cmd


def _csv_rows(text: str) -> tuple[list[str], list[list[str]]]:
    rows = [r for r in csv.reader(io.StringIO(text)) if r]
    if not rows:
        raise ValueError("CSV 읽기 실패: 빈 파일")
    if rows[-1][0] == "[HasHeaderRowAtEnd]":
        return rows[-2], rows[1:-2]
    return rows[0], rows[1:]


def time_segments(text: str, segments_s: dict) -> dict:
    """실시간 재생 CSV → 구간(시퀀스 시간 s)별 프레임·GPU 시간(ms) 평균·p95·최대, 최저 FPS.
    프레임 시각은 기록 시작부터 FrameTime 누적(시퀀스 시작과 맵 로드 직후로 같다고 봄, 수 프레임 오차)"""
    header, data = _csv_rows(text)
    col = {name: i for i, name in enumerate(header)}
    if "FrameTime" not in col:
        raise ValueError("CSV 읽기 실패: FrameTime 열 없음")
    ft = col["FrameTime"]
    t = 0.0
    stamped = []
    for r in data:
        if ft < len(r) and r[ft] != "":
            t += float(r[ft]) / 1000.0
            stamped.append((t, r))
    end = max(b for _, b in segments_s.values())
    if not stamped or stamped[-1][0] < end:
        raise ValueError(
            f"CSV 읽기 실패: 기록 {stamped[-1][0] if stamped else 0:.1f}s < 시퀀스 {end:.1f}s"
        )
    out = {}
    for name, (a, b) in segments_s.items():
        if name in BENCH_SKIP_SEGMENTS:
            continue
        rows = [r for ts, r in stamped if a <= ts < b]
        row: dict = {"frames": len(rows)}
        for stat in ("FrameTime", "GPUTime"):
            i = col.get(stat)
            if i is None:
                continue
            v = [float(r[i]) for r in rows if i < len(r) and r[i] != ""]
            if v:
                row[stat] = {
                    "mean": round(sum(v) / len(v), 2),
                    "p95": round(_p95(v), 2),
                    "max": round(max(v), 2),
                }
        if "FrameTime" in row:
            row["fps_mean"] = round(1000.0 / row["FrameTime"]["mean"], 1)
            row["fps_min"] = round(1000.0 / row["FrameTime"]["max"], 1)
        out[name] = row
    return out


def shot_times(segments_s: dict) -> list[tuple[str, float]]:
    """비교 사진 시각: 구간마다 가운데와 끝 직전(0.1 s 전)"""
    out = []
    for name, (a, b) in segments_s.items():
        if name in BENCH_SKIP_SEGMENTS:
            continue
        out += [(f"{name}_mid", (a + b) / 2), (f"{name}_end", b - 0.1)]
    return sorted(out, key=lambda x: x[1])


def judge(result: dict | None, nonce: str) -> tuple[bool, str]:
    """결과 JSON 판정: 없음·nonce 불일치·ok 거짓이면 실패"""
    if result is None:
        return False, "결과 JSON 없음"
    if result.get("nonce") != nonce:
        return (
            False,
            f"nonce 불일치(기대 {nonce}, 실제 {result.get('nonce')!r}): 묵은 결과",
        )
    if not result.get("ok"):
        return False, "ok 거짓"
    return True, ""


def summarize(step: str, result: dict | None) -> dict:
    """결과 JSON 에서 보고용 핵심 값만"""
    if not result:
        return {}
    out: dict = {}
    for key in ("parts", "placements", "actors_matched", "seconds"):
        if key in result:
            out[key] = result[key]
    if result.get("failures"):
        out["failures"] = result["failures"][:20]
        out["failure_count"] = len(result["failures"])
    if result.get("error"):
        out["error"] = result["error"].strip().splitlines()[-3:]
    if step == "ghost":
        out["ghost_test"] = result.get("ghost_test", {})
        out["scalability_restored"] = result.get("scalability_restored")
    if step == "capture":
        out["ceiling_luma"] = result.get("ceiling_luma", {})
        out["scalability_restored"] = result.get("scalability", {}).get("restored")
        out["toggle_checks"] = result.get("toggle_checks", {})
        out["toggle_noise"] = result.get("toggle_noise")
        out["shots"] = {
            k: {
                kk: v[kk]
                for kk in (
                    "ok",
                    "ceiling_luma",
                    "why",
                    "hidden_groups",
                    "hidden_actors",
                )
                if kk in v
            }
            for k, v in result.get("shots", {}).items()
        }
    return out


def scan_editor_log(text: str) -> dict:
    """에디터 로그 → 재질 사용 플래그 경고 줄 수·예시, Warning·Error 줄 수"""
    usage, warnings, errors = [], 0, 0
    for line in text.splitlines():
        if "Warning:" in line:
            warnings += 1
        if "Error:" in line:
            errors += 1
        severe = "Warning:" in line or "Error:" in line
        if (
            severe
            and USAGE_FLAG_RE.search(line)
            and any(w in line for w in USAGE_FLAG_WORDS)
        ):
            usage.append(line.strip()[:300])
    return {
        "usage_flag": len(usage),
        "usage_flag_lines": usage[:5],
        "warnings": warnings,
        "errors": errors,
    }


def parse_scalability(text: str) -> list[int]:
    """'0,1,2' → [0, 1, 2](0~4)"""
    try:
        values = [int(v) for v in text.split(",") if v.strip()]
    except ValueError as e:
        raise argparse.ArgumentTypeError(
            f"--scalability 읽기 실패: {text!r}(예: 3 또는 0,1,2,3,4)"
        ) from e
    if not values or any(v < 0 or v > 4 for v in values):
        raise argparse.ArgumentTypeError(f"--scalability 범위 오류: {text!r}(0~4)")
    return values


# --- 실행 파일 찾기 ---------------------------------------------------------------------
def find_exe(arg: str | None, env: str, patterns: tuple[str, ...], what: str) -> Path:
    """인자 → 환경 변수 → 알려진 설치 경로(가장 높은 버전) 순"""
    for value in (arg, os.environ.get(env)):
        if value:
            p = Path(value)
            if not p.is_file():
                raise StepError(f"{what} 찾기 실패: {p} 없음")
            return p
    hits = sorted(h for pat in patterns for h in glob.glob(pat))
    if not hits:
        raise StepError(f"{what} 찾기 실패: --{what} 또는 {env} 지정 필요")
    return Path(hits[-1])


def find_editor(arg: str | None, project: Path) -> Path:
    """에디터: 인자·환경 변수, 없으면 .uproject EngineAssociation 버전 설치 경로"""
    if arg or os.environ.get("UE_EDITOR_EXE"):
        return find_exe(arg, "UE_EDITOR_EXE", (), "editor")
    assoc = json.loads(project.read_text(encoding="utf-8")).get("EngineAssociation", "")
    exact = Path(
        f"C:/Program Files/Epic Games/UE_{assoc}/Engine/Binaries/Win64/UnrealEditor.exe"
    )
    if assoc and exact.is_file():
        return exact
    return find_exe(None, "UE_EDITOR_EXE", EDITOR_GLOBS, "editor")


# --- 부작용 ---------------------------------------------------------------------------
def run_process(cmd: list[str], env: dict, log_path: Path, timeout: float) -> int:
    """창 없이 실행, 출력은 로그 파일로. 시간 초과면 프로세스 트리 종료 뒤 StepError"""
    import psutil

    log_path.parent.mkdir(parents=True, exist_ok=True)
    flags = CREATE_NO_WINDOW if os.name == "nt" else 0
    with open(log_path, "w", encoding="utf-8", errors="replace") as out:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            env=env,
            creationflags=flags,
        )
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                parent = psutil.Process(proc.pid)
                for child in parent.children(recursive=True):
                    child.kill()
                parent.kill()
            except psutil.NoSuchProcess:
                pass
            proc.wait(timeout=30)
            raise StepError(
                f"{Path(cmd[0]).name} 시간 초과({timeout:.0f}s), 로그 {log_path}"
            ) from None


def _kill_tree(pid: int) -> None:
    import psutil

    try:
        parent = psutil.Process(pid)
        for child in parent.children(recursive=True):
            child.kill()
        parent.kill()
    except psutil.NoSuchProcess:
        pass


def run_perf_variant(
    cmd: list[str], csv_dir: Path, log_path: Path, timeout: float
) -> str:
    """게임을 띄워 새 CSV 가 끝까지 써지면([HasHeaderRowAtEnd]) 프로세스 트리를 끄고 CSV 본문 반환.
    콘솔로 시작한 기록은 끝나도 게임이 저절로 꺼지지 않음"""
    before = set(csv_dir.glob("*.csv")) if csv_dir.is_dir() else set()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    flags = CREATE_NO_WINDOW if os.name == "nt" else 0
    text = None
    with open(log_path, "w", encoding="utf-8", errors="replace") as out:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        t0 = time.monotonic()
        try:
            while time.monotonic() - t0 < timeout:
                new = (
                    sorted(set(csv_dir.glob("*.csv")) - before)
                    if csv_dir.is_dir()
                    else []
                )
                if new:
                    try:
                        body = new[-1].read_text(encoding="utf-8", errors="replace")
                    except PermissionError:  # 게임이 아직 쓰는 중(Windows 파일 잠금)
                        body = ""
                    if "[HasHeaderRowAtEnd]" in body:
                        text = body
                        break
                if proc.poll() is not None:
                    break
                time.sleep(2.0)
        finally:
            _kill_tree(proc.pid)
            proc.wait(timeout=30)
    if text is None:
        raise StepError(
            f"perf 측정 실패: 완성된 CSV 없음(종료 코드 {proc.returncode}), 로그 {log_path}"
        )
    return text


def perf(args: argparse.Namespace, build_dir: Path) -> dict:
    """판마다 게임 모드를 새로 띄워 프레임·GPU 시간 측정"""
    editor = find_editor(args.editor, args.project)
    cmd_exe = editor.with_name("UnrealEditor-Cmd.exe")
    exe = cmd_exe if cmd_exe.is_file() else editor
    csv_dir = args.project.parent / "Saved" / "Profiling" / "CSV"
    names = perf_variants(args.perf_variants)
    res = parse_res_list(args.perf_res)[0]
    out: dict = {
        "res": list(res),
        "windowed": args.perf_windowed,
        "frames": PERF_FRAMES,
        "skip": PERF_SKIP,
        "variants": {},
    }
    for key, name in zip(run_keys(names), names):
        t0 = time.perf_counter()
        log.info("perf 판 시작: %s", key)
        cmd = perf_command(exe, args.project, name, res, args.perf_windowed)
        log_path = build_dir / "logs" / f"perf-{key.replace('#', '_')}.log"
        try:
            text = run_perf_variant(cmd, csv_dir, log_path, args.timeout)
            row = parse_csv_profile(text, PERF_SKIP)
        except (StepError, ValueError) as e:
            row = {"error": str(e)}
        row["settings"] = PERF_VARIANTS[name]
        row["s"] = round(time.perf_counter() - t0, 1)
        out["variants"][key] = row
        log.info("perf 판 끝: %s fps=%s", key, row.get("fps"))
    out["ok"] = all("error" not in r for r in out["variants"].values())
    (build_dir / "results").mkdir(parents=True, exist_ok=True)
    (build_dir / "results" / "perf.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return out


def _window_rect(pids: set[int]) -> tuple[int, int, int, int] | None:
    """프로세스(들)의 보이는 최상위 창 중 가장 큰 것의 클라이언트 영역(화면 좌표, 물리 픽셀)"""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            rc = wintypes.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(rc))
            pt = wintypes.POINT(0, 0)
            user32.ClientToScreen(hwnd, ctypes.byref(pt))
            w, h = rc.right - rc.left, rc.bottom - rc.top
            if w > 0 and h > 0:
                found.append((w * h, hwnd, (pt.x, pt.y, pt.x + w, pt.y + h)))
        return True

    user32.EnumWindows(each, 0)
    if not found:
        return None
    _, hwnd, rect = max(found)
    user32.SetForegroundWindow(hwnd)  # 다른 창에 가려지지 않게(막혀도 무시)
    return rect


def run_bench_live(
    cmd: list[str],
    csv_dir: Path,
    shots: list[tuple[str, float]],
    out_dir: Path,
    log_path: Path,
    timeout: float,
) -> tuple[str, dict]:
    """게임 창을 띄워 CSV 기록이 시작된 시각을 시퀀스 0 s 로 보고, 정해진 시각마다 창 화면을 PNG 로 저장.
    CSV 가 끝까지 써지면 프로세스 트리를 끄고 (CSV 본문, 사진별 실제 시각) 반환"""
    import ctypes

    import psutil
    from PIL import ImageGrab

    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    before = set(csv_dir.glob("*.csv")) if csv_dir.is_dir() else set()
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.png"):
        old.unlink()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    taken: dict = {}
    text = None
    with open(log_path, "w", encoding="utf-8", errors="replace") as out:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        start = time.monotonic()
        try:
            t0 = None
            while t0 is None and time.monotonic() - start < timeout:
                if csv_dir.is_dir() and set(csv_dir.glob("*.csv")) - before:
                    t0 = time.monotonic()
                elif proc.poll() is not None:
                    break
                else:
                    time.sleep(0.05)
            if t0 is None:
                raise StepError(f"bench 실패: CSV 기록 시작 안 됨, 로그 {log_path}")
            pids = {proc.pid} | {c.pid for c in psutil.Process(proc.pid).children(True)}
            for label, at in shots:
                wait = t0 + at - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                rect = _window_rect(pids)
                if rect is None:
                    taken[label] = {"error": "게임 창 없음"}
                    continue
                img = ImageGrab.grab(bbox=rect, all_screens=True)
                img.save(out_dir / f"{label}.png")
                taken[label] = {
                    "t": round(time.monotonic() - t0, 2),
                    "size": list(img.size),
                }
            while time.monotonic() - start < timeout:
                new = sorted(set(csv_dir.glob("*.csv")) - before)
                if new:
                    try:
                        body = new[-1].read_text(encoding="utf-8", errors="replace")
                    except PermissionError:  # 아직 쓰는 중
                        body = ""
                    if "[HasHeaderRowAtEnd]" in body:
                        text = body
                        break
                if proc.poll() is not None:
                    break
                time.sleep(1.0)
        finally:
            _kill_tree(proc.pid)
            proc.wait(timeout=30)
    if text is None:
        raise StepError(f"bench 실패: 완성된 CSV 없음, 로그 {log_path}")
    return text, taken


def bench(args: argparse.Namespace, build_dir: Path, seq: dict) -> dict:
    """해상도 × 판마다 벤치 맵을 실제 게임 창으로 재생: 구간별 프레임·GPU 시간, 시각별 창 사진(현재 판과의 차이)"""
    sys.path.insert(0, str(PIPELINE / "unreal"))
    import shot_image  # 순수 Python PNG 지표

    editor = find_editor(args.editor, args.project)
    cmd_exe = editor.with_name("UnrealEditor-Cmd.exe")
    exe = cmd_exe if cmd_exe.is_file() else editor
    csv_dir = args.project.parent / "Saved" / "Profiling" / "CSV"
    variants = perf_variants(args.bench_variants or ",".join(BENCH_VARIANTS))
    shots = shot_times(seq["segments_s"])
    out: dict = {"map": seq["map"], "shots": shots, "runs": {}}
    for w, h in parse_res_list(args.bench_res):
        for name in variants:
            key = f"{w}x{h}_{name}"
            t0 = time.perf_counter()
            log.info("bench 시작: %s", key)
            cmd = bench_command(exe, args.project, seq, (w, h), name)
            row: dict = {"res": [w, h], "variant": name}
            try:
                text, row["shots"] = run_bench_live(
                    cmd,
                    csv_dir,
                    shots,
                    build_dir / "bench" / key,
                    build_dir / "logs" / f"bench-{key}.log",
                    args.timeout,
                )
                row["segments"] = time_segments(text, seq["segments_s"])
            except (StepError, ValueError) as e:
                row["error"] = str(e)
            row["s"] = round(time.perf_counter() - t0, 1)
            out["runs"][key] = row
            log.info("bench 끝: %s %s", key, row.get("error", "ok"))
        base = build_dir / "bench" / f"{w}x{h}_current"
        for name in variants:
            key = f"{w}x{h}_{name}"
            if name == "current" or "error" in out["runs"][key]:
                continue
            diffs = {}
            for label, _ in shots:
                a, b = base / f"{label}.png", build_dir / "bench" / key / f"{label}.png"
                if a.is_file() and b.is_file():
                    try:
                        diffs[label] = round(shot_image.mean_abs_diff(a, b), 2)
                    except ValueError as e:  # 창 크기가 다르면
                        diffs[label] = str(e)
            out["runs"][key]["diff_vs_current"] = diffs
    out["ok"] = all("error" not in r for r in out["runs"].values())
    (build_dir / "results").mkdir(parents=True, exist_ok=True)
    (build_dir / "results" / "bench_runs.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return out


def read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def setup(args: argparse.Namespace) -> dict:
    """블렌더 내장 파이썬으로 PyYAML 을 pipeline/.pylib 에 설치(언리얼 3.11 은 순수 Python 부분만 사용)"""
    blender = find_exe(args.blender, "BLENDER_EXE", BLENDER_GLOBS, "blender")
    pythons = sorted(blender.parent.glob("*/python/bin/python.exe"))
    if not pythons:
        raise StepError(
            f"블렌더 파이썬 찾기 실패: {blender.parent}/<버전>/python/bin/python.exe 없음"
        )
    cmd = [
        str(pythons[-1]),
        "-m",
        "pip",
        "install",
        "--upgrade",
        "--target",
        str(PYLIB),
        PYYAML,
        "--only-binary",
        ":all:",
    ]
    code = run_process(
        cmd, os.environ.copy(), REPO / "build" / "setup.log", args.timeout
    )
    ok = code == 0 and (PYLIB / "yaml" / "__init__.py").is_file()
    return {"ok": ok, "exit_code": code, "pylib": str(PYLIB)}


def run_step(
    step: str, args: argparse.Namespace, space_dir: Path, build_dir: Path
) -> dict:
    """한 단계 실행 → 결과 JSON 판정"""
    nonce = uuid.uuid4().hex
    env = os.environ.copy()
    env.update(
        {
            "SPACE_ID": args.space,
            "SPACE_DIR": str(space_dir),
            "SPACE_BUILD_DIR": str(build_dir),
            "SPACE_RUN_NONCE": nonce,
            "SPACE_CAPTURE_SCALABILITY": ",".join(str(v) for v in args.scalability),
            "SPACE_REBUILD_SHARED": "1" if args.rebuild_shared else "0",
            "SPACE_CAPTURE_MODE": "ghost" if step == "ghost" else "shots",
            "SPACE_GHOST_VARIANTS": args.ghost_variants,
            "PYTHONUTF8": "1",
        }
    )
    result_name = "parts" if step == "parts" else UE_STEPS[step][1]
    result_path = build_dir / "results" / f"{result_name}.json"
    result_path.unlink(missing_ok=True)
    log_path = build_dir / "logs" / f"{step}.log"
    if step == "parts":
        blender = find_exe(args.blender, "BLENDER_EXE", BLENDER_GLOBS, "blender")
        script = PIPELINE / "blender_build_parts.py"
        cmd = [
            str(blender),
            "-b",
            "--factory-startup",
            "--python",
            str(script),
            "--",
            "--space",
            str(space_dir),
        ]
        cmd += ["--out", str(build_dir)]
    else:
        editor = find_editor(args.editor, args.project)
        script = PIPELINE / "unreal" / UE_STEPS[step][0]
        cmd = [
            str(editor),
            str(args.project),
            "-RenderOffscreen",
            "-unattended",
            "-nosplash",
            "-nosound",
        ]
        cmd.append(f"-ExecutePythonScript={script}")
        # 에디터 로그는 프로젝트 Saved/Logs 에서 실행마다 덮이므로 단계별로 따로 남김
        cmd.append(f"-ABSLOG={build_dir / 'logs' / f'{step}-editor.log'}")
    t0 = time.perf_counter()
    log.info("단계 시작: %s", step)
    code = run_process(cmd, env, log_path, args.timeout)
    result = read_json(result_path)
    ok, why = judge(result, nonce)
    editor_log = None
    if step in UE_STEPS:
        abslog = build_dir / "logs" / f"{step}-editor.log"
        if abslog.is_file():
            editor_log = scan_editor_log(
                abslog.read_text(encoding="utf-8", errors="replace")
            )
            if ok and editor_log["usage_flag"]:
                ok, why = False, f"재질 사용 플래그 경고 {editor_log['usage_flag']}건"
        elif ok:
            ok, why = False, f"에디터 로그 없음: {abslog}"
    out = {
        "ok": ok,
        "s": round(time.perf_counter() - t0, 1),
        "exit_code": code,
        "result": str(result_path),
    }
    if editor_log is not None:
        out["editor_log"] = editor_log
    if why:
        out["why"] = why
        out["log"] = str(log_path)
    out.update(summarize(step, result))
    log.info("단계 끝: %s ok=%s %.1fs", step, ok, out["s"])
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="공간 하나를 블렌더·언리얼 단계로 실행(창 없이)",
        epilog=(
            "예:\n"
            "  uv run --script pipeline/run_space.py dt-space setup\n"
            "  uv run --script pipeline/run_space.py dt-space all --scalability 0,1,2,3,4\n"
            "  uv run --script pipeline/run_space.py dt-space level --rebuild-shared\n\n"
            "실행 파일 찾는 순서: 인자 → BLENDER_EXE·UE_EDITOR_EXE → 알려진 설치 경로\n"
            '출력: stdout 에 {"space", "steps": {단계: {ok, s, …}}, "ok"} JSON\n'
            "exit code: 0 전부 통과, 1 단계 실패, 2 사용법 오류"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("space", help="공간 id(spaces/<id>)")
    parser.add_argument(
        "command", choices=("setup", *STEPS, "all", "ghost", "perf", "bench")
    )
    parser.add_argument("--blender", help="blender.exe 경로")
    parser.add_argument("--editor", help="UnrealEditor.exe 경로")
    parser.add_argument(
        "--project",
        type=Path,
        default=Path(os.environ.get("UE_PROJECT") or REPO / "Test" / "Test.uproject"),
        help=".uproject(기본: UE_PROJECT 또는 저장소 Test/Test.uproject)",
    )
    parser.add_argument(
        "--scalability",
        type=parse_scalability,
        default=[3],
        help="촬영 확장성 단계(예: 0,1,2,3,4)",
    )
    parser.add_argument(
        "--rebuild-shared",
        action="store_true",
        help="공용 재질(/Game/Spaces/Shared) 다시 만들기",
    )
    parser.add_argument(
        "--ghost-variants",
        default="",
        help="ghost 비교 판(쉼표, 기본 전부: current,lumen_temporal_off,fxaa,taa,screen_traces_off,hwrt_on,hwrt_off)",
    )
    parser.add_argument(
        "--perf-variants",
        default="",
        help="perf 비교 판(쉼표, 같은 판 반복 가능, 기본: "
        + ",".join(PERF_DEFAULT)
        + ")",
    )
    parser.add_argument(
        "--perf-res",
        default=f"{PERF_RES[0]}x{PERF_RES[1]}",
        help="perf 해상도(기본 1280x720)",
    )
    parser.add_argument(
        "--perf-windowed",
        action="store_true",
        help="perf 를 실제 게임 창으로(화면 표시 비용 포함, 기본은 오프스크린)",
    )
    parser.add_argument(
        "--bench-res",
        default=BENCH_RES,
        help=f"bench 해상도(쉼표, 기본 {BENCH_RES})",
    )
    parser.add_argument(
        "--bench-variants",
        default="",
        help="bench 판(쉼표, 기본: " + ",".join(BENCH_VARIANTS) + ")",
    )
    parser.add_argument(
        "--timeout", type=float, default=1800.0, help="단계별 제한 시간(s)"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stderr
    )
    args = build_parser().parse_args(argv)
    space_dir = REPO / "spaces" / args.space
    if not (space_dir / "floorplan.yaml").is_file():
        log.error("공간 읽기 실패: %s 없음", space_dir / "floorplan.yaml")
        return EXIT_USAGE
    if not args.project.is_file():
        log.error(
            "프로젝트 읽기 실패: %s 없음(--project 또는 UE_PROJECT)", args.project
        )
        return EXIT_USAGE
    report: dict = {"space": args.space, "steps": {}}
    try:
        if args.command == "setup":
            report["steps"]["setup"] = setup(args)
        elif args.command == "perf":
            report["steps"]["perf"] = perf(args, REPO / "build" / args.space)
        else:
            if not (PYLIB / "yaml" / "__init__.py").is_file():
                raise StepError(
                    f"PyYAML 없음: 먼저 'uv run --script pipeline/run_space.py {args.space} setup' 실행"
                )
            build_dir = REPO / "build" / args.space
            for step in steps_for(args.command):
                report["steps"][step] = run_step(step, args, space_dir, build_dir)
                if step == "bench" and report["steps"][step]["ok"]:
                    seq = read_json(build_dir / "results" / "bench.json")
                    report["steps"]["bench_runs"] = bench(args, build_dir, seq)
                if not report["steps"][step]["ok"]:
                    break
    except StepError as e:
        report["error"] = str(e)
    report["ok"] = "error" not in report and all(
        s["ok"] for s in report["steps"].values()
    )
    print(json.dumps(report, ensure_ascii=False))
    return EXIT_OK if report["ok"] else EXIT_FAILED


def _utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    _utf8_streams()
    sys.exit(main())
