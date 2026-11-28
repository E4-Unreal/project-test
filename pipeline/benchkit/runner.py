"""벤치 실행(부작용): 해상도 × 판마다 시퀀스 테스트·고정 카메라 테스트를 창 없이 띄우고 출력 파일을 모음.

- 판마다 순차 실행: GPU 를 독점해야 측정이 오염되지 않음
- 판 하나가 끝날 때마다 bench_runs.json 을 원자적으로 씀. resume 은 계획 해시가 같을 때만, 결과 있고 오류 없는 판을 건너뜀
- DefaultEngine.ini: 쓰기 전 원문을 build/<id>/DefaultEngine.ini.bak 로 남기고 끝나면(실패해도) 되돌림.
  강제 종료로 못 되돌렸으면 다음 시작 때 백업부터 복원
- Saved/Config/*/GameUserSettings.ini 도 같은 방식으로 지킴: 게임이 끝날 때 확장성(sg.*)·해상도를 저장해 다음 실행과
  사용자 게임 설정까지 바뀜(2026-11-28 확인)
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from .apt import AptIni, apt_command
from .config import Variant, res_name
from .csvprof import CsvProfile, match_outputs

log = logging.getLogger("benchkit")


class RunnerError(RuntimeError):
    """실행 준비·재개 실패(원인과 고치는 법 포함)"""


def run_keys(names: list[str]) -> list[str]:
    """반복된 판 이름에 #2, #3 을 붙인 결과 키"""
    seen: dict[str, int] = {}
    out = []
    for n in names:
        seen[n] = seen.get(n, 0) + 1
        out.append(n if seen[n] == 1 else f"{n}#{seen[n]}")
    return out


def safe_name(key: str) -> str:
    """결과 키 → 파일·폴더 이름('sp100#2' → 'sp100_2')"""
    return key.replace("#", "_")


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """임시 파일에 쓴 뒤 바꿔치기(중간에 끊겨도 반쪽 파일 없음)"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def write_json_atomic(path: Path, data: dict) -> None:
    """JSON(UTF-8) 원자적 쓰기"""
    write_bytes_atomic(
        path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
    )


def splice_preserving_newlines(raw: bytes, block: str) -> bytes:
    """ini 원문 바이트에 자동 블록을 끼움. 원문 줄바꿈(CRLF·LF)을 그대로 씀"""
    text = raw.decode("utf-8")
    nl = "\r\n" if "\r\n" in text else "\n"
    new = AptIni.splice(text.replace("\r\n", "\n"), block)
    return new.replace("\n", nl).encode("utf-8")


def _new_files(folder: Path, before: set, pattern: str) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(set(folder.rglob(pattern)) - before)


def _snapshot(folder: Path, pattern: str) -> set:
    return set(folder.rglob(pattern)) if folder.is_dir() else set()


class BenchRunner:
    """계획 하나를 해상도 × 판으로 실행"""

    def __init__(
        self,
        plan: dict,
        plan_hash: str,
        exe: Path,
        project: Path,
        build_dir: Path,
        run_process: Callable[[list[str], dict, Path, float], int],
        timeout: float = 1800.0,
    ) -> None:
        self.plan = plan
        self.plan_hash = plan_hash
        self.exe = exe
        self.project = project
        self.build_dir = build_dir
        self.run_process = run_process
        self.timeout = timeout
        saved = project.parent / "Saved"
        self.csv_dir = saved / "Profiling" / "CSV"
        self.shot_dir = saved / "Screenshots"
        self.ini = project.parent / "Config" / "DefaultEngine.ini"
        self.ini_backup = build_dir / "DefaultEngine.ini.bak"
        self.user_config = saved / "Config"
        self.user_backup_dir = build_dir / "GameUserSettings.bak"
        self.runs_path = build_dir / "results" / "bench_runs.json"

    # --- DefaultEngine.ini ------------------------------------------------------------
    def restore_ini(self) -> bool:
        """백업이 있으면 DefaultEngine.ini·GameUserSettings.ini 를 백업 바이트 그대로 되돌리고 백업 삭제. 되돌렸으면 True"""
        restored = False
        if self.ini_backup.is_file():
            write_bytes_atomic(self.ini, self.ini_backup.read_bytes())
            self.ini_backup.unlink()
            log.info("DefaultEngine.ini 복원: %s", self.ini)
            restored = True
        if self.user_backup_dir.is_dir():
            for bak in sorted(self.user_backup_dir.glob("*/GameUserSettings.ini")):
                dest = self.user_config / bak.parent.name / bak.name
                write_bytes_atomic(dest, bak.read_bytes())
                bak.unlink()
                log.info("GameUserSettings.ini 복원: %s", dest)
                restored = True
            shutil.rmtree(self.user_backup_dir)
        return restored

    def _backup_user_settings(self) -> None:
        for f in sorted(self.user_config.glob("*/GameUserSettings.ini")):
            write_bytes_atomic(
                self.user_backup_dir / f.parent.name / f.name, f.read_bytes()
            )

    @contextmanager
    def ini_applied(self):
        """지난 강제 종료 백업 복원 → 원문 백업 → 자동 블록 쓰기 → (끝나면 실패해도) 복원"""
        if self.restore_ini():
            log.warning("지난 실행이 ini 를 되돌리지 못하고 끝남: 백업에서 복원")
        raw = self.ini.read_bytes()
        new = splice_preserving_newlines(raw, AptIni.block(self.plan))
        write_bytes_atomic(self.ini_backup, raw)
        self._backup_user_settings()
        try:
            write_bytes_atomic(self.ini, new)
            yield self.ini
        finally:
            self.restore_ini()

    # --- 실행 -------------------------------------------------------------------------
    def run(self, res: tuple[int, int], variant: Variant, key: str) -> dict:
        """판 하나: 시퀀스 테스트(방별 구간 FPS) → 고정 카메라 테스트(카메라별 FPS·스크린샷)"""
        run_id = f"{res_name(res)}_{key}"
        out: dict = {
            "res": res_name(res),
            "variant": variant.name,
            "key": key,
            "settings": {"ini": variant.ini, "cvars": variant.cvars},
            "sequence": {},
            "static": {},
            "errors": [],
        }
        t0 = time.perf_counter()
        for kind in ("sequence", "static"):
            log.info("bench 시작: %s %s", run_id, kind)
            t1 = time.perf_counter()
            try:
                self._run_kind(kind, res, variant, run_id, out)
            except (RunnerError, ValueError, OSError) as e:
                out["errors"].append(f"{kind}: {e}")
            log.info("bench 끝: %s %s %.0fs", run_id, kind, time.perf_counter() - t1)
        out["s"] = round(time.perf_counter() - t0, 1)
        return out

    def _run_kind(
        self, kind: str, res: tuple[int, int], variant: Variant, run_id: str, out: dict
    ) -> None:
        b_csv = _snapshot(self.csv_dir, "*.csv")
        b_png = _snapshot(self.shot_dir, "*.png")
        cmd = apt_command(self.exe, self.project, kind, res, variant)
        log_path = self.build_dir / "logs" / f"bench-{safe_name(run_id)}-{kind}.log"
        code = self.run_process(cmd, os.environ.copy(), log_path, self.timeout)
        csvs = _new_files(self.csv_dir, b_csv, "*.csv")
        by_name = {p.name: p for p in csvs}
        missing = f"CSV 없음(종료 코드 {code}), 로그 {log_path}"
        if kind == "sequence":
            rooms = sorted(self.plan["rooms"])
            found = match_outputs(list(by_name), rooms, "Sequence")
            for rid in rooms:
                if rid not in found:
                    out["sequence"][rid] = {"error": missing}
                    out["errors"].append(f"sequence {rid}: {missing}")
                    continue
                prof = CsvProfile.parse(_read(by_name[found[rid]]))
                spans = self.plan["rooms"][rid]["segments_s"]
                out["sequence"][rid] = {"segments": prof.segments(spans)}
            return
        labels = [c["label"] for c in self.plan["cameras"]]
        room_of = {c["label"]: c["room"] for c in self.plan["cameras"]}
        found = match_outputs(list(by_name), labels, "StaticCamera")
        pngs = _new_files(self.shot_dir, b_png, "*.png")
        for label in labels:
            row: dict = {"room": room_of[label]}
            if label in found:
                row.update(CsvProfile.parse(_read(by_name[found[label]])).summary())
            else:
                row["error"] = missing
                out["errors"].append(f"static {label}: {missing}")
            shot = [p for p in pngs if p.stem.startswith(label)]
            if shot:
                dest = (
                    self.build_dir
                    / "bench"
                    / room_of[label]
                    / safe_name(run_id)
                    / f"{label}.png"
                )
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(shot[-1]), dest)
                row["screenshot"] = str(dest)
            else:
                row["screenshot_error"] = "스크린샷 없음"
                out["errors"].append(f"static {label}: 스크린샷 없음")
            out["static"][label] = row

    def load_previous(self, resume: bool) -> dict:
        """resume 이면 지난 결과(계획 해시 같을 때만), 아니면 빈 결과"""
        fresh = {"plan_hash": self.plan_hash, "map": self.plan["map"], "runs": {}}
        if not resume:
            return fresh
        if not self.runs_path.is_file():
            return fresh
        prev = json.loads(self.runs_path.read_text(encoding="utf-8"))
        if prev.get("plan_hash") != self.plan_hash:
            raise RunnerError(
                f"bench 재개 실패: 계획이 바뀜(지난 {prev.get('plan_hash')}, 지금 {self.plan_hash}), "
                "--resume 없이 처음부터 실행"
            )
        prev["runs"] = {
            k: v for k, v in prev.get("runs", {}).items() if not v.get("errors")
        }
        return prev

    def collect(
        self,
        resolutions: tuple[tuple[int, int], ...],
        variants: tuple[Variant, ...],
        resume: bool = False,
    ) -> dict:
        """해상도 × 판 전부 실행(끝난 판은 건너뜀) → bench_runs.json 내용"""
        data = self.load_previous(resume)
        keys = run_keys([v.name for v in variants])
        new = [f"{res_name(res)}_{k}" for res in resolutions for k in keys]
        # 재개로 판을 더할 때 지난 판이 보고서에서 빠지지 않게 지난 순서 뒤에 새 판만 붙임
        prev = data.get("order", []) if resume else []
        order = prev + [r for r in new if r not in prev]
        todo = [
            (res, v, k)
            for res in resolutions
            for v, k in zip(variants, keys)
            if f"{res_name(res)}_{k}" not in data["runs"]
        ]
        log.info(
            "bench 판 %d개 중 %d개 실행(건너뜀 %d)",
            len(order),
            len(todo),
            len(order) - len(todo),
        )
        with self.ini_applied():
            for i, (res, v, k) in enumerate(todo, 1):
                run_id = f"{res_name(res)}_{k}"
                data["runs"][run_id] = self.run(res, v, k)
                data["order"] = order
                write_json_atomic(self.runs_path, data)
                log.info("bench 진행: %d/%d %s", i, len(todo), run_id)
        data["order"] = order
        data["errors"] = [
            f"{rid} {e}"
            for rid in order
            for e in data["runs"].get(rid, {}).get("errors", [])
        ]
        data["ok"] = not data["errors"] and all(rid in data["runs"] for rid in order)
        write_json_atomic(self.runs_path, data)
        return data


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")
