"""녹화 결과 보관 테스트: 결과 JSON 에 적힌 파일만 고르기(옛 실행 파일 제외), 실행 폴더 이름, 같은 결과 건너뛰기,
보관 루트 덮어쓰기, 본 checkout 찾기, 빠진 파일 오류.
"""

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
from lb_bench import archive


def _write(path: Path, data: bytes | str = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)
    return path


@pytest.fixture
def results(tmp_path):
    """build/<id>/results 견본: 여닫이 사례 하나(push·pull + 합성), 회전 하나, 옛 이름 영상(골라지면 안 됨)"""
    r = tmp_path / "results"
    lb = r / "levelbuilder"
    cams = lb / "videos" / "cameras"
    push = _write(cams / "open_D1_Left_push.mp4")
    pull = _write(cams / "open_D1_Left_pull.mp4")
    _write(lb / "videos" / "open_D1_Left.mp4")
    turn = _write(lb / "videos" / "R01_turn.mp4")
    _write(lb / "videos" / "open_D1_LeafL.mp4")  # 옛 실행
    frame = _write(lb / "keep" / "LS_A_Bench_Open_D1_Left" / "push.closed.png")
    tframe = _write(lb / "keep" / "LS_A_Bench_R01" / "turn.warmup.png")
    record = {
        "ok": True,
        "exit_code": 0,
        "sequences": {
            "LS_A_Bench_Open_D1_Left": {
                "ok": True,
                "opening": "D1",
                "cameras": {"push": {"video": str(push)}, "pull": {"video": str(pull)}},
                "frames": {"push.closed": str(frame)},
            },
            "LS_A_Bench_R01": {
                "ok": True,
                "video": str(turn),
                "cameras": {"turn": {"video": str(turn)}},
                "frames": {"turn.warmup": str(tframe)},
            },
        },
    }
    _write(lb / "levelbuilder_record.json", json.dumps(record))
    _write(lb / "levelbuilder_bench.json", "{}")
    _write(r / "bench_plan.json", json.dumps({"asset": "A", "space_id": "a-space"}))
    _write(r / "bench_quality.json", "{}")
    _write(r / "bench_compare_R01_1920x1080_view_front.png")
    return r


def test_select_only_files_in_record(results):
    report = json.loads((results / archive.RECORD).read_text(encoding="utf-8"))
    rels = [rel for _, rel in archive.select_files(results, report)]
    assert rels == [
        "bench/bench_compare_R01_1920x1080_view_front.png",
        "bench_plan.json",
        "bench_quality.json",
        "keep/LS_A_Bench_Open_D1_Left/push.closed.png",
        "keep/LS_A_Bench_R01/turn.warmup.png",
        "levelbuilder_bench.json",
        "levelbuilder_record.json",
        "videos/R01_turn.mp4",
        "videos/cameras/open_D1_Left_pull.mp4",
        "videos/cameras/open_D1_Left_push.mp4",
        "videos/open_D1_Left.mp4",
    ]
    assert not any("LeafL" in r for r in rels)


def test_run_name():
    assert (
        archive.run_name(datetime(2026, 11, 29, 9, 25, 36), "6e69fd6abc")
        == "20261129-092536_6e69fd6"
    )


def test_archive_copies_then_skips_same_record(results, tmp_path):
    root = tmp_path / "Saved" / "LevelBuilder"
    first = archive.archive_run(results, root, "6e69fd6abc")
    run = Path(first["dir"])
    assert first["ok"] and not first["skipped"] and first["copied"] == 11
    assert run.parent == root / "A" / "Runs" and run.name.endswith("_6e69fd6")
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["record_ok"] is True and manifest["failed"] == []
    assert (
        len(manifest["files"]) == 11 and (run / "videos" / "open_D1_Left.mp4").is_file()
    )
    assert not list((root / "A" / "Runs").glob(".tmp-*"))
    again = archive.archive_run(results, root, "6e69fd6abc")
    assert again["skipped"] and again["dir"] == first["dir"]
    forced = archive.archive_run(results, root, "6e69fd6abc", force=True)
    assert (
        not forced["skipped"] and forced["dir"] != first["dir"]
    )  # 같은 시각이면 해시 꼬리로 구분


def test_missing_file_fails(results, tmp_path):
    (results / "levelbuilder" / "videos" / "R01_turn.mp4").unlink()
    with pytest.raises(archive.ArchiveError, match="파일 없음"):
        archive.archive_run(results, tmp_path / "root", "abc1234")
    assert not (tmp_path / "root" / "A" / "Runs").exists()


def test_missing_record_fails(tmp_path):
    with pytest.raises(archive.ArchiveError, match="bench·record"):
        archive.archive_run(tmp_path, tmp_path / "root", "abc1234")


def test_results_root_override(monkeypatch, tmp_path):
    monkeypatch.setenv(archive.ENV, str(tmp_path / "env"))
    assert archive.results_root(tmp_path, str(tmp_path / "arg")) == tmp_path / "arg"
    assert archive.results_root(tmp_path) == tmp_path / "env"


def test_main_checkout_from_worktree(tmp_path, monkeypatch):
    monkeypatch.delenv(archive.ENV, raising=False)
    main = tmp_path / "main"
    main.mkdir()
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }

    def git(*a, cwd=main):
        subprocess.run(
            ["git", *a], cwd=cwd, check=True, capture_output=True, env=env, timeout=30
        )

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "init")
    git("worktree", "add", "-q", str(tmp_path / "wt"))
    assert archive.main_checkout(tmp_path / "wt").resolve() == main.resolve()
    assert (
        archive.results_root(tmp_path / "wt")
        == archive.main_checkout(tmp_path / "wt") / "Test" / "Saved" / "LevelBuilder"
    )
    assert len(archive.head_commit(tmp_path / "wt")) == 40
