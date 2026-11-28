"""여닫이 카메라 영상 좌우 합성(부작용): 왼쪽 push, 오른쪽 pull → videos/open_<ID>_<사례>.mp4.

- 입력: 실행기 녹화 결과(levelbuilder_record.json)의 사례별 카메라 영상(videos/cameras/<영상>_<카메라>.mp4)
- ffmpeg 는 imageio-ffmpeg 가 주는 실행 파일을 인자 목록(셸 없음)·시간 제한으로 부름. hstack, H.264(yuv420p)
- 증분: 입력 두 파일 해시 + 매개변수 + 코드 버전 키가 매니페스트(videos/compose_manifest.json)와 같고 출력이 있으면
  건너뜀(--force 면 전부). 출력은 임시 파일에 쓴 뒤 os.replace
- 사례끼리 독립이라 병렬(jobs), 결과는 입력 순서
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .runner import write_json_atomic

log = logging.getLogger("lb_bench")

CODE_VERSION = 1  # 합성 명령이 바뀌면 올림(증분 키)
LEFT, RIGHT = "push", "pull"
MANIFEST = "compose_manifest.json"
PARAMS = {"filter": "hstack", "codec": "libx264", "crf": 18, "pix_fmt": "yuv420p"}
TIMEOUT_S = 600.0


@dataclass(frozen=True)
class Pair:
    """합성 하나: 왼쪽·오른쪽 카메라 영상 → 출력"""

    name: str
    left: Path
    right: Path
    out: Path


def pairs_from_report(report: dict, videos_dir: Path) -> list[Pair]:
    """녹화 결과 → 합성 목록(여닫이 사례 중 push·pull 영상이 둘 다 있는 것, 시퀀스 이름 순)"""
    out = []
    for name, row in sorted((report.get("sequences") or {}).items()):
        cams = row.get("cameras") or {}
        if not row.get("opening") or not all(
            (cams.get(c) or {}).get("video") for c in (LEFT, RIGHT)
        ):
            continue
        left = Path(cams[LEFT]["video"])
        stem = left.stem.removesuffix(f"_{LEFT}")
        out.append(
            Pair(stem, left, Path(cams[RIGHT]["video"]), videos_dir / f"{stem}.mp4")
        )
    return out


def _file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def compose_key(pair: Pair) -> str:
    """증분 키: 입력 두 파일 내용 + 매개변수 + 코드 버전"""
    text = json.dumps(
        [_file_hash(pair.left), _file_hash(pair.right), PARAMS, CODE_VERSION],
        sort_keys=True,
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def compose_args(ffmpeg: str, left: Path, right: Path, out: Path) -> list[str]:
    """ffmpeg 인자: 두 영상 높이가 같아야 함(실행기 녹화는 같은 해상도), 짧은 쪽에서 끝"""
    return [
        ffmpeg,
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-i",
        str(left),
        "-i",
        str(right),
        "-filter_complex",
        "[0:v][1:v]hstack=inputs=2:shortest=1[v]",
        "-map",
        "[v]",
        "-c:v",
        PARAMS["codec"],
        "-crf",
        str(PARAMS["crf"]),
        "-pix_fmt",
        PARAMS["pix_fmt"],
        "-an",
        "-f",
        "mp4",
        str(out),
    ]


def _compose_one(ffmpeg: str, pair: Pair, timeout: float) -> str | None:
    """하나 합성. 실패 이유(성공이면 None)"""
    tmp = pair.out.with_name(pair.out.name + ".tmp")
    pair.out.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run(
            compose_args(ffmpeg, pair.left, pair.right, tmp),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        tmp.unlink(missing_ok=True)
        return f"ffmpeg 시간 초과 {timeout:.0f} s"
    if r.returncode != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        return f"ffmpeg 종료 코드 {r.returncode}: {r.stderr.strip()[-300:]}"
    os.replace(tmp, pair.out)
    return None


def compose_all(
    pairs: list[Pair],
    videos_dir: Path,
    force: bool = False,
    jobs: int = 2,
    timeout: float = TIMEOUT_S,
    ffmpeg: str | None = None,
) -> dict:
    """합성 목록 → {ok, rebuilt, skipped, failed[{name, why}], s}. 매니페스트는 주 스레드가 원자적으로 씀"""
    t0 = time.perf_counter()
    if not pairs:
        return {"ok": True, "rebuilt": 0, "skipped": 0, "failed": [], "s": 0.0}
    if ffmpeg is None:
        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    manifest_path = videos_dir / MANIFEST
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {}
    failed, todo, keys, skipped = [], [], {}, 0
    for p in pairs:
        missing = [str(x) for x in (p.left, p.right) if not x.is_file()]
        if missing:
            failed.append({"name": p.name, "why": f"입력 영상 없음 {missing}"})
            continue
        keys[p.name] = compose_key(p)
        if force or manifest.get(p.name) != keys[p.name] or not p.out.is_file():
            todo.append(p)
        else:
            skipped += 1
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        whys = list(pool.map(lambda p: _compose_one(ffmpeg, p, timeout), todo))
    for p, why in zip(todo, whys, strict=True):
        if why is None:
            manifest[p.name] = keys[p.name]
            log.info("합성 완료: %s", p.out.name)
        else:
            manifest.pop(p.name, None)
            failed.append({"name": p.name, "why": why})
            log.error("합성 실패: %s: %s", p.name, why)
    write_json_atomic(manifest_path, manifest)
    rebuilt = len(todo) - sum(1 for w in whys if w is not None)
    return {
        "ok": not failed,
        "rebuilt": rebuilt,
        "skipped": skipped,
        "failed": failed,
        "s": round(time.perf_counter() - t0, 1),
    }
