"""run_space 테스트: 판정(nonce·ok), 단계 목록, 확장성 인자, bench 명령 구성"""

import argparse
import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "run_space", Path(__file__).resolve().parents[1] / "run_space.py"
)
run_space = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(run_space)


def test_judge_requires_matching_nonce_and_ok():
    assert run_space.judge(None, "n1") == (False, "결과 JSON 없음")
    ok, why = run_space.judge({"ok": True, "nonce": "old"}, "n1")
    assert not ok and "묵은 결과" in why
    assert run_space.judge({"ok": False, "nonce": "n1"}, "n1") == (False, "ok 거짓")
    assert run_space.judge({"ok": True, "nonce": "n1"}, "n1") == (True, "")


def test_steps_for():
    assert run_space.steps_for("all") == ["parts", "level", "check", "capture"]
    assert run_space.steps_for("check") == ["check"]


@pytest.mark.parametrize(
    ("text", "want"), [("3", [3]), ("0,1,2,3,4", [0, 1, 2, 3, 4]), (" 2 , 4 ", [2, 4])]
)
def test_parse_scalability(text, want):
    assert run_space.parse_scalability(text) == want


@pytest.mark.parametrize("text", ["5", "a", "", "-1"])
def test_parse_scalability_rejects(text):
    with pytest.raises(argparse.ArgumentTypeError):
        run_space.parse_scalability(text)


def test_unknown_space_is_usage_error(capsys):
    assert run_space.main(["no-such-space", "parts"]) == run_space.EXIT_USAGE


def test_ghost_is_separate_command():
    assert run_space.steps_for("ghost") == ["ghost"]
    assert "ghost" not in run_space.steps_for("all")
    assert run_space.UE_STEPS["ghost"] == ("ue_capture.py", "ghost")


def test_summarize_ghost_keeps_metrics():
    gt = {"realtime": {"diff": 3.4}, "variants": {"current": {"diff": 2.0}}}
    out = run_space.summarize("ghost", {"ghost_test": gt, "scalability_restored": True})
    assert out["ghost_test"] == gt and out["scalability_restored"] is True


# 수정 전 dt-space 에디터 로그에서 옮긴 실제 줄(양성 대조)
LOG_USAGE_LINES = (
    "[2026.11.27-02.22.52:703][  0]LogMaterial: Display: Material "
    "/Game/Spaces/Shared/Materials/M_Space_Master.M_Space_Master needed to have new flag set "
    "bUsedWithNanite !\n"
    "[2026.11.27-02.22.52:711][  0]MapCheck: Warning: M_Space_Master "
    "/Game/Spaces/Shared/Materials/M_Space_Master.M_Space_Master 머티리얼에 bUsedWithNanite "
    "사용 플래그가 빠져 있었습니다. 머티리얼 에셋이 재저장되지 않은 경우\n"
)


def test_scan_editor_log_finds_usage_flag_lines():
    got = run_space.scan_editor_log(LOG_USAGE_LINES + "LogTemp: Error: x\n")
    assert got["usage_flag"] == 1  # MapCheck 경고만, LogMaterial Display 안내는 제외
    assert got["warnings"] == 1 and got["errors"] == 1


def test_scan_editor_log_ignores_other_lines():
    text = (
        "LogInit: Warning: bUsedWithNanite mentioned without the f-word\nLogTemp: ok\n"
    )
    assert run_space.scan_editor_log(text)["usage_flag"] == 0


# --- bench: 실행 흐름은 benchkit, 여기서는 명령 구성만(CSV·ini·명령 조립 테스트는 test_benchkit.py) ---------
def test_perf_command_removed():
    """perf 는 bench --variants 로 합침"""
    with pytest.raises(SystemExit):
        run_space.build_parser().parse_args(["dt-space", "perf"])
    assert not hasattr(run_space, "perf")


def test_bench_is_separate_from_steps():
    assert run_space.steps_for("bench") == []
    assert "bench" not in run_space.steps_for("all")
    args = run_space.build_parser().parse_args(
        ["dt-space", "bench", "--variants", "sp100,sp50", "--resume"]
    )
    assert args.variants == "sp100,sp50" and args.resume


def test_bench_report_needs_runs(tmp_path, capsys):
    args = run_space.build_parser().parse_args(["dt-space", "bench-report"])
    with pytest.raises(run_space.StepError, match="먼저 bench 실행"):
        run_space.bench_report(args, run_space.REPO / "spaces" / "dt-space", tmp_path)


def test_report_key_changes_with_inputs():
    k = run_space.report_key(b"runs", b"plan", "sp100", 1.0)
    assert k == run_space.report_key(b"runs", b"plan", "sp100", 1.0)
    assert k != run_space.report_key(b"runs2", b"plan", "sp100", 1.0)
    assert k != run_space.report_key(b"runs", b"plan", "sp100", 2.0)
