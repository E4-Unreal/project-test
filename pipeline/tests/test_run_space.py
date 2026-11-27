"""run_space 순수 함수 테스트: 판정(nonce·ok), 단계 목록, 확장성 인자"""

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
