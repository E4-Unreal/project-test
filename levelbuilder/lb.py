#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "psutil>=5.9",
#   "pyyaml==6.0.3",
#   "numpy>=2.0",
#   "pillow>=10.0",
#   "matplotlib>=3.9",
#   "imageio-ffmpeg>=0.5",
# ]
# ///
"""공간 하나를 블렌더·언리얼 단계로 실행(창 없이), 단계별 결과 JSON 의 ok·nonce 로 판정.

단계: setup(PyYAML 설치) · parts(블렌더 부품) · level(언리얼 임포트·배치) · check(언리얼 검사) · capture(촬영) · all
- ghost: 카메라 이동 잔상 진단 촬영(all 에 들지 않음, 결과 results/ghost.json)
- bench: 방별 성능·화질 테스트(엔진 AutomatedPerfTesting, 창 없이, all 에 들지 않음). 계획·실행·보고서는 lb_bench
- bench-report: 측정 없이 bench_runs.json 으로 보고서만(결과가 같으면 다시 그리지 않음)
- bench-seq·record: 언리얼 테스트 실행기(LevelBuilderTest 커맨드릿)를 부르는 얇은 진입점. 측정·녹화·판정은 플러그인 C++,
  bench 가 만든 시퀀스·계획(results/bench_plan.json)을 쓴다. 결과 results/levelbuilder/levelbuilder_{bench,record}.json
  - record 뒤 여닫이 카메라 영상(push·pull)을 좌우로 붙여 videos/open_<ID>_<사례>.mp4(lb_bench/video.py, 증분)
  - record 뒤(또는 archive 단독) 이번 실행 결과를 본 checkout Test/Saved/LevelBuilder/<Asset>/Runs/<시각>_<커밋>/ 에 보관
    (lb_bench/archive.py, build 는 다시 만들 수 있는 작업 폴더)
- 입력: spaces/<id>/{floorplan,scene,expect}.yaml, 생성물: build/<id>/(parts.blend, fbx/, results/, shots/, logs/)
- 에디터·블렌더 종료 코드는 판정에 쓰지 않음(언리얼 139 등). 단계 시작 전 결과 JSON 삭제, nonce 대조
- 언리얼 단계는 에디터 로그의 재질 사용 플래그(bUsedWith…) 경고가 1건이라도 있으면 실패, 그 밖의 Warning·Error 줄 수는 요약
- 단계 증분 실행 없음(사용자 결정: 최적화는 나중). bench 는 --resume 으로 끝난 판을 건너뛰고, 보고서는 증분
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lb_bench.archive import ArchiveError, archive_run, head_commit, results_root
from lb_bench.config import BenchConfig, ConfigError
from lb_bench.plan import BenchPlan, plan_hash
from lb_bench.report import BenchReport
from lb_bench.runner import BenchRunner, RunnerError, write_json_atomic
from lb_bench.video import compose_all, pairs_from_report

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
    "level": ("lb_build.py", "level"),
    "check": ("lb_check.py", "check"),
    "capture": ("lb_capture.py", "capture"),
    "ghost": ("lb_capture.py", "ghost"),
    "bench": ("lb_bench_sequence.py", "bench"),
}
BLENDER_GLOBS = ("C:/Program Files/Blender Foundation/Blender */blender.exe",)
EDITOR_GLOBS = (
    "C:/Program Files/Epic Games/UE_*/Engine/Binaries/Win64/UnrealEditor.exe",
)
CREATE_NO_WINDOW = 0x08000000
# 재질 사용 플래그 빠짐 경고: "MapCheck: Warning: … 머티리얼에 bUsedWithNanite 사용 플래그가 빠져 있었습니다"
# (에디터 언어에 따라 문구 다름). 같은 이름이 든 "LogMaterial: Display: … needed to have new flag set" 은
# 플래그를 켤 때(스크립트의 set_material_usage 포함) 늘 나오는 안내라 세지 않음
USAGE_FLAG_RE = re.compile(r"(?<!\w)bUsedWith\w+")
USAGE_FLAG_WORDS = ("flag", "플래그")

log = logging.getLogger("lb")


class StepError(RuntimeError):
    """단계 실행 실패(결과에 남길 원인 포함)"""


# --- 순수 함수 ------------------------------------------------------------------------
def steps_for(command: str) -> list[str]:
    """하위 명령 → 차례로 실행할 단계 목록(bench 는 따로 처리)"""
    if command == "all":
        return list(STEPS)
    if command in ("bench", "archive") or command in TEST_MODES:
        return []
    return [command]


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


def read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def setup(args: argparse.Namespace) -> dict:
    """블렌더 내장 파이썬으로 PyYAML 을 levelbuilder/.pylib 에 설치(언리얼 3.11 은 순수 Python 부분만 사용)"""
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
    step: str,
    args: argparse.Namespace,
    space_dir: Path,
    build_dir: Path,
    extra_env: dict | None = None,
) -> dict:
    """한 단계 실행 → 결과 JSON 판정"""
    nonce = uuid.uuid4().hex
    env = os.environ.copy()
    env.update(extra_env or {})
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
        script = PIPELINE / "lb_blender.py"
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


def game_exe(args: argparse.Namespace) -> Path:
    """게임 모드 실행 파일: 에디터 옆 UnrealEditor-Cmd.exe(없으면 에디터)"""
    editor = find_editor(args.editor, args.project)
    cmd_exe = editor.with_name("UnrealEditor-Cmd.exe")
    return cmd_exe if cmd_exe.is_file() else editor


def bench(
    args: argparse.Namespace, space_dir: Path, build_dir: Path, report: dict
) -> None:
    """설정 → 계획(JSON) → 에디터로 시퀀스·벤치 맵 준비 → 해상도 × 판 실행 → 보고서"""
    from lb_plan.model import build_model

    config = BenchConfig.load(space_dir).with_overrides(args.variants, args.resolutions)
    plan_json = BenchPlan.from_model(build_model(space_dir), config).to_json()
    digest = plan_hash(plan_json)
    plan_path = build_dir / "results" / "bench_plan.json"
    runner = BenchRunner(
        plan_json,
        digest,
        game_exe(args),
        args.project,
        build_dir,
        run_process,
        args.timeout,
    )
    if runner.restore_ini():  # 지난 실행이 강제 종료로 ini 를 못 되돌렸으면 먼저 복원
        log.warning("DefaultEngine.ini 를 지난 백업에서 복원")
    if args.resume:
        runner.load_previous(True)  # 계획이 바뀌었으면 준비 전에 거부
    write_json_atomic(plan_path, plan_json)
    step = run_step(
        "bench", args, space_dir, build_dir, {"SPACE_BENCH_PLAN": str(plan_path)}
    )
    report["steps"]["bench"] = step
    if not step["ok"]:
        return
    runs = runner.collect(config.resolutions, config.variants, args.resume)
    report["steps"]["bench_runs"] = {
        "ok": runs["ok"],
        "runs": len(runs["runs"]),
        "errors": runs["errors"][:20],
        "result": str(runner.runs_path),
    }
    report["steps"]["bench_report"] = bench_report(args, space_dir, build_dir)


TEST_MODES = {"bench-seq": "bench", "record": "record"}
TEST_TIMEOUT_S = 7200.0  # 시퀀스 22개, 실측 기준 약 33분. 프로세스 하나당 시간 제한은 실행기가 따로 건다


def levelbuilder_test(args: argparse.Namespace, build_dir: Path, command: str) -> dict:
    """언리얼 테스트 실행기 커맨드릿 실행: -run=LevelBuilderTest -mode=bench|record -plan -out. 판정은 C++ 결과 JSON"""
    mode = TEST_MODES[command]
    plan_path = build_dir / "results" / "bench_plan.json"
    if not plan_path.is_file():
        raise StepError(
            f"{plan_path} 없음: 먼저 'lb.py {args.space} bench' 로 시퀀스·계획 준비"
        )
    out_dir = build_dir / "results"
    report_path = out_dir / "levelbuilder" / f"levelbuilder_{mode}.json"
    report_path.unlink(missing_ok=True)
    cmd = [
        str(game_exe(args)),
        str(args.project),
        "-run=LevelBuilderTest",
        f"-mode={mode}",
        f"-plan={plan_path}",
        f"-out={out_dir}",
        "-unattended",
        "-nosplash",
        "-stdout",
        "-FullStdOutLogOutput",
    ]
    log_path = build_dir / "logs" / f"levelbuilder-{mode}.log"
    t0 = time.perf_counter()
    code = run_process(
        cmd, os.environ.copy(), log_path, max(args.timeout, TEST_TIMEOUT_S)
    )
    result = read_json(report_path)
    ok = code == 0 and bool(result) and result.get("ok") is True
    return {
        "ok": ok,
        "exit_code": code,
        "s": round(time.perf_counter() - t0, 1),
        "result": str(report_path),
        "log": str(log_path),
        **(
            {}
            if ok
            else {"why": f"커맨드릿 종료 코드 {code}(0 성공, 1 실행 실패, 2 판정 실패)"}
        ),
    }


def compose_videos(args: argparse.Namespace, build_dir: Path) -> dict:
    """녹화 결과의 여닫이 카메라 영상 → 좌우 합성(왼쪽 push, 오른쪽 pull). 녹화 판정과 별개로 영상이 있는 사례만"""
    root = build_dir / "results" / "levelbuilder"
    report = read_json(root / "levelbuilder_record.json") or {}
    pairs = pairs_from_report(report, root / "videos")
    return {
        **compose_all(pairs, root / "videos", force=args.force, jobs=args.jobs),
        "pairs": len(pairs),
    }


def archive_results(args: argparse.Namespace, build_dir: Path) -> dict:
    """이번 녹화 결과 → 테스트 결과 보관 폴더(같은 결과면 건너뜀, --force 면 새로)"""
    root = results_root(REPO, args.results_dir)
    return archive_run(build_dir / "results", root, head_commit(REPO), force=args.force)


REPORT_SOURCES = ("report.py", "quality.py")


def report_key(runs: bytes, plan: bytes, reference: str, tolerance: float) -> str:
    """보고서 증분 키: 결과·계획 내용 + 판정 매개변수 + 보고서 코드"""
    h = hashlib.sha256()
    for part in (runs, plan, f"{reference}|{tolerance}".encode()):
        h.update(hashlib.sha256(part).digest())
    for name in REPORT_SOURCES:
        h.update((PIPELINE / "lb_bench" / name).read_bytes())
    return h.hexdigest()[:16]


def bench_report(args: argparse.Namespace, space_dir: Path, build_dir: Path) -> dict:
    """bench_runs.json → 판정·그래프·비교 이미지(키가 같고 출력이 있으면 건너뜀)"""
    results = build_dir / "results"
    runs_path, plan_path = results / "bench_runs.json", results / "bench_plan.json"
    for p in (runs_path, plan_path):
        if not p.is_file():
            raise StepError(f"bench 보고서 실패: {p} 없음(먼저 bench 실행)")
    config = BenchConfig.load(space_dir)
    runs_b, plan_b = runs_path.read_bytes(), plan_path.read_bytes()
    key = report_key(runs_b, plan_b, config.reference, config.tolerance_pct)
    manifest = results / "bench_report.manifest.json"
    prev = read_json(manifest) or {}
    t0 = time.perf_counter()
    if (
        not args.force
        and prev.get("key") == key
        and all(
            Path(p).is_file()
            for p in [
                prev.get("graph", ""),
                prev.get("tradeoff", ""),
                *prev.get("sheets", []),
            ]
        )
    ):
        log.info("bench 보고서 건너뜀: 결과 같음(--force 로 다시)")
        return {"ok": True, "skipped": True, **prev}
    rep = BenchReport(
        json.loads(runs_b.decode("utf-8")),
        json.loads(plan_b.decode("utf-8")),
        config.reference,
        args.jobs,
    )
    out = rep.write(results, config.tolerance_pct)
    out.update(key=key, s=round(time.perf_counter() - t0, 1))
    write_json_atomic(manifest, out)
    return {"ok": True, "skipped": False, **out}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="공간 하나를 블렌더·언리얼 단계로 실행(창 없이)",
        epilog=(
            "예:\n"
            "  uv run --script levelbuilder/lb.py dt-space setup\n"
            "  uv run --script levelbuilder/lb.py dt-space all --scalability 0,1,2,3,4\n"
            "  uv run --script levelbuilder/lb.py dt-space level --rebuild-shared\n"
            "  uv run --script levelbuilder/lb.py dt-space bench --variants sp100,sp50\n"
            "  uv run --script levelbuilder/lb.py dt-space bench --resume\n"
            "  uv run --script levelbuilder/lb.py dt-space bench-report\n"
            "  uv run --script levelbuilder/lb.py dt-space archive --results-dir D:/lb-results\n\n"
            "실행 파일 찾는 순서: 인자 → BLENDER_EXE·UE_EDITOR_EXE → 알려진 설치 경로\n"
            '출력: stdout 에 {"space", "steps": {단계: {ok, s, …}}, "ok"} JSON\n'
            "exit code: 0 전부 통과, 1 단계 실패, 2 사용법 오류"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("space", help="공간 id(spaces/<id>)")
    parser.add_argument(
        "command",
        choices=(
            "setup",
            *STEPS,
            "all",
            "ghost",
            "bench",
            "bench-report",
            *TEST_MODES,
            "archive",
        ),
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
        "--variants",
        default="",
        help="bench 판 덮어쓰기(쉼표, 같은 판 반복 가능, 예: sp100,sp100,sp50; 기본은 설정)",
    )
    parser.add_argument(
        "--resolutions",
        default="",
        help="bench 해상도 덮어쓰기(쉼표, 예: 1280x720; 기본은 설정)",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="bench: 계획이 같으면 끝난 판(결과 있고 오류 없음)을 건너뜀",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="bench-report·record·archive: 결과가 같아도 보고서·합성 영상·보관본을 다시 만듦",
    )
    parser.add_argument(
        "--jobs", "-j", type=int, default=4, help="보고서 화질 계산·영상 합성 스레드 수"
    )
    parser.add_argument(
        "--timeout", type=float, default=1800.0, help="단계별 제한 시간(s)"
    )
    parser.add_argument(
        "--results-dir",
        help="record·archive: 테스트 결과 보관 루트(기본 LB_TEST_RESULTS_DIR 또는 본 checkout Test/Saved/LevelBuilder)",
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
        elif args.command == "bench-report":
            report["steps"]["bench_report"] = bench_report(
                args, space_dir, REPO / "build" / args.space
            )
        else:
            if not (PYLIB / "yaml" / "__init__.py").is_file():
                raise StepError(
                    f"PyYAML 없음: 먼저 'uv run --script levelbuilder/lb.py {args.space} setup' 실행"
                )
            build_dir = REPO / "build" / args.space
            if args.command == "bench":
                bench(args, space_dir, build_dir, report)
            elif args.command in TEST_MODES:
                report["steps"][args.command] = levelbuilder_test(
                    args, build_dir, args.command
                )
                if args.command == "record":
                    report["steps"]["compose"] = compose_videos(args, build_dir)
                    report["steps"]["archive"] = archive_results(args, build_dir)
            elif args.command == "archive":
                report["steps"]["archive"] = archive_results(args, build_dir)
            for step in steps_for(args.command):
                report["steps"][step] = run_step(step, args, space_dir, build_dir)
                if not report["steps"][step]["ok"]:
                    break
    except (StepError, ConfigError, RunnerError, ArchiveError) as e:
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
