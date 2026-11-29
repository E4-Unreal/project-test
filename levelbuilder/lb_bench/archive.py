"""녹화 실행 결과 보관(부작용 분리): build/<id>/results(다시 만들 수 있는 작업 폴더)에서 이번 실행 결과만 골라
언리얼 프로젝트 Saved/LevelBuilder/<Asset>/Runs/<YYYYMMDD-HHMMSS>_<커밋 7자>/ 에 복사.

- 위치: 본 checkout 의 Test/Saved(worktree 를 지워도 남음). LB_TEST_RESULTS_DIR·--results-dir 로 바꿈
  - Saved 는 엔진 생성물 자리(자동화 Saved/Automation, MRQ Saved/MovieRenders, 이 플러그인 Tools 메뉴 Saved/LevelBuilder)
- 고르기: 녹화 결과 JSON(levelbuilder_record.json)에 적힌 영상·대표 프레임과 그 합성 영상, 벤치 계획·보고서.
  JSON 에 없는 옛 실행 파일(옛 이름 영상 등)은 빠짐
- 실행 이름의 시각은 녹화 결과 JSON 수정 시각(보관한 시각 아님). 같은 녹화 결과(JSON 해시)는 다시 복사하지 않음
- 복사는 임시 폴더에 한 뒤 이름 바꾸기(중간에 끊겨도 반쪽 실행 폴더 없음)
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from .video import pairs_from_report

ENV = "LB_TEST_RESULTS_DIR"
RECORD = "levelbuilder/levelbuilder_record.json"
BENCH = "levelbuilder/levelbuilder_bench.json"
PLAN_FILES = (
    "bench_plan.json",
    "bench_runs.json",
    "bench_quality.json",
    "bench_quality.png",
    "bench_tradeoff.png",
)
COMPARE_GLOB = "bench_compare_*.png"
MANIFEST = "manifest.json"
GIT_TIMEOUT_S = 30.0


class ArchiveError(RuntimeError):
    """보관 실패(원인과 고치는 법 포함)"""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_name(when: datetime, commit: str) -> str:
    """실행 폴더 이름: YYYYMMDD-HHMMSS_<커밋 7자>"""
    return f"{when:%Y%m%d-%H%M%S}_{commit[:7]}"


def select_files(results_dir: Path, report: dict) -> list[tuple[Path, str]]:
    """보관할 (원본, 실행 폴더 안 상대 경로) 목록. 녹화 결과 JSON 에 적힌 것만, 상대 경로 순, 중복 제거"""
    lb = results_dir / "levelbuilder"
    out: dict[str, Path] = {}
    for rel in (RECORD, BENCH):
        if (results_dir / rel).is_file():
            out[Path(rel).name] = results_dir / rel
    for name in PLAN_FILES:
        if (results_dir / name).is_file():
            out[name] = results_dir / name
    for p in sorted(results_dir.glob(COMPARE_GLOB)):
        out[f"bench/{p.name}"] = p
    for seq, row in sorted((report.get("sequences") or {}).items()):
        for cam in (row.get("cameras") or {}).values():
            video = cam.get("video")
            if video:
                v = Path(video)
                sub = "videos/cameras" if row.get("opening") else "videos"
                out[f"{sub}/{v.name}"] = v
        for key, frame in sorted((row.get("frames") or {}).items()):
            out[f"keep/{seq}/{key}.png"] = Path(frame)
    for pair in pairs_from_report(report, lb / "videos"):
        if (
            pair.out.is_file()
        ):  # 합성은 lb.py record 만 함(Tools 메뉴 녹화는 카메라별 영상까지)
            out[f"videos/{pair.out.name}"] = pair.out
    return sorted(((src, rel) for rel, src in out.items()), key=lambda x: x[1])


def main_checkout(repo: Path) -> Path:
    """worktree 여도 본 checkout 폴더(git common dir 의 부모)"""
    try:
        r = subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "rev-parse",
                "--path-format=absolute",
                "--git-common-dir",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_S,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise ArchiveError(
            f"본 checkout 찾기 실패: git rev-parse({e}), --results-dir 로 지정"
        ) from e
    return Path(r.stdout.strip()).parent


def head_commit(repo: Path) -> str:
    """지금 checkout 의 커밋(7자 이상)"""
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_S,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise ArchiveError(f"커밋 읽기 실패: git rev-parse HEAD({e})") from e
    return r.stdout.strip()


def results_root(repo: Path, override: str | None = None) -> Path:
    """보관 루트: 인자 → LB_TEST_RESULTS_DIR → 본 checkout Test/Saved/LevelBuilder"""
    chosen = override or os.environ.get(ENV)
    if chosen:
        return Path(chosen)
    return main_checkout(repo) / "Test" / "Saved" / "LevelBuilder"


def _existing_run(runs: Path, key: str) -> Path | None:
    for m in sorted(runs.glob(f"*/{MANIFEST}")):
        try:
            if json.loads(m.read_text(encoding="utf-8")).get("record_sha256") == key:
                return m.parent
        except (OSError, ValueError):
            continue
    return None


def archive_run(
    results_dir: Path, root: Path, commit: str, force: bool = False
) -> dict:
    """녹화 결과 → <root>/<Asset>/Runs/<실행>/. 같은 녹화 결과가 이미 있으면 건너뜀(force 면 새로 복사)"""
    t0 = time.perf_counter()
    record = results_dir / RECORD
    plan_path = results_dir / "bench_plan.json"
    if not record.is_file() or not plan_path.is_file():
        raise ArchiveError(
            f"보관 실패: {record} 또는 {plan_path} 없음(먼저 lb.py <id> bench·record)"
        )
    report = json.loads(record.read_text(encoding="utf-8"))
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    key = _sha256(record)
    runs = root / plan["asset"] / "Runs"
    found = None if force else _existing_run(runs, key)
    if found is not None:
        return {
            "ok": True,
            "skipped": True,
            "dir": str(found),
            "copied": 0,
            "s": round(time.perf_counter() - t0, 1),
        }
    files = select_files(results_dir, report)
    missing = [str(src) for src, _ in files if not src.is_file()]
    if missing:
        raise ArchiveError(
            f"보관 실패: 결과 JSON 에 적힌 파일 없음 {missing[:5]}(총 {len(missing)})"
        )
    name = run_name(datetime.fromtimestamp(record.stat().st_mtime), commit)
    final = runs / name
    if final.exists():
        name = f"{name}_{key[:6]}"
        final = runs / name
    tmp = runs / f".tmp-{name}"
    if tmp.exists():
        shutil.rmtree(tmp)
    entries = []
    for src, rel in files:
        dst = tmp / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        entries.append(
            {"path": rel, "bytes": dst.stat().st_size, "sha256": _sha256(dst)}
        )
    seqs = report.get("sequences") or {}
    manifest = {
        "space_id": plan.get("space_id"),
        "asset": plan["asset"],
        "commit": commit,
        "record_sha256": key,
        "record_ok": report.get("ok"),
        "record_exit_code": report.get("exit_code"),
        "sequences": len(seqs),
        "failed": sorted(k for k, r in seqs.items() if not r.get("ok")),
        "files": entries,
    }
    (tmp / MANIFEST).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    os.replace(tmp, final)
    return {
        "ok": True,
        "skipped": False,
        "dir": str(final),
        "copied": len(entries),
        "s": round(time.perf_counter() - t0, 1),
    }
