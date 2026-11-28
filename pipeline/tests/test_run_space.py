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


# --- perf: 게임 모드 CSV 프로파일 ---------------------------------------------------------
def _csv_profile(
    frames: list[tuple[float, float, float]], late_col: bool = True
) -> str:
    """실제 출력과 같은 모양: 첫 줄 머리, 프레임 줄, 끝에 열이 늘어난 완전한 머리 + [HasHeaderRowAtEnd]"""
    head = ["EVENTS", "FrameTime", "GPUTime", "GPU/Lumen"]
    lines = [",".join(head)]
    for ft, gpu, lumen in frames:
        lines.append(f",{ft},{gpu},{lumen}" + (",0.5" if late_col else ""))
    lines.append(",".join(head + (["GPU/Shadows"] if late_col else [])))
    lines.append("[HasHeaderRowAtEnd],1,[platform],Windows")
    return "\n".join(lines) + "\n"


def test_parse_csv_profile_skips_warmup_and_reads_end_header():
    text = _csv_profile([(100.0, 99.0, 50.0)] * 3 + [(30.0, 29.0, 10.0)] * 4)
    out = run_space.parse_csv_profile(text, skip=3)
    assert out["frames"] == 4
    assert out["FrameTime"] == {"mean": 30.0, "p95": 30.0}
    assert out["fps"] == pytest.approx(33.3)
    # 끝 머리에만 있는 열(GPU/Shadows)도 읽고, 패스는 평균 큰 순
    assert out["gpu_passes"] == [
        {"pass": "Lumen", "ms": 10.0},
        {"pass": "Shadows", "ms": 0.5},
    ]


def test_parse_csv_profile_without_end_header():
    text = "EVENTS,FrameTime\n,10\n,20\n"
    out = run_space.parse_csv_profile(text, skip=0)
    assert out["FrameTime"]["mean"] == 15.0


@pytest.mark.parametrize("text", ["", _csv_profile([(1.0, 1.0, 1.0)])])
def test_parse_csv_profile_rejects_empty(text):
    with pytest.raises(ValueError, match="CSV 읽기 실패"):
        run_space.parse_csv_profile(text, skip=5)


def test_perf_variants_default_repeats_current_and_rejects_unknown():
    names = run_space.perf_variants("")
    assert names[0] == names[-1] == "current"
    assert run_space.run_keys(names)[-1] == "current#2"
    with pytest.raises(run_space.StepError, match="모르는 판"):
        run_space.perf_variants("current,turbo")


def test_perf_command_puts_ini_override_and_starts_csv_after_load(tmp_path):
    cmd = run_space.perf_command(tmp_path / "ue.exe", tmp_path / "p.uproject", "rt_off")
    assert "-game" in cmd and "-RenderOffscreen" in cmd
    assert not any(c.startswith("-csvCaptureFrames") for c in cmd)
    exec_cmds = next(c for c in cmd if c.startswith("-ExecCmds="))
    assert exec_cmds.endswith(f"csvprofile frames={run_space.PERF_FRAMES}")
    assert "-ini:Engine:[/Script/Engine.RendererSettings]:r.RayTracing=False" in cmd


def test_perf_is_separate_command():
    assert "perf" not in run_space.steps_for("all")


# --- bench: AutomatedPerfTesting 플러그인 ---------------------------------------------
BENCH = {
    "map": "/Game/S/Bench/L_S_Bench",
    "rooms": {
        "R02": {"sequence": "/Game/S/Bench/LS_S_Bench_R02"},
        "R01": {"sequence": "/Game/S/Bench/LS_S_Bench_R01"},
    },
}


def test_parse_res_list():
    assert run_space.parse_res_list("1920x1080, 1280x720") == [
        (1920, 1080),
        (1280, 720),
    ]
    with pytest.raises(run_space.StepError, match="해상도 읽기 실패"):
        run_space.parse_res_list("1080p")


def test_apt_ini_block_lists_rooms_and_static_settings():
    block = run_space.apt_ini_block(BENCH)
    assert block.startswith(run_space.APT_INI_BEGIN)
    # 방 이름 순, 소프트 오브젝트 경로(.이름), 배열은 먼저 비움
    assert block.index('ComboName="R01"') < block.index('ComboName="R02"')
    assert 'Sequence="/Game/S/Bench/LS_S_Bench_R01.LS_S_Bench_R01"' in block
    assert "!MapsAndSequencesToTest=ClearArray" in block
    assert "+MapsToTest=/Game/S/Bench/L_S_Bench.L_S_Bench" in block
    assert "bCaptureScreenshots=True" in block


def test_splice_ini_replaces_block_and_is_idempotent():
    base = "[A]\nx=1\n"
    once = run_space.splice_ini(base, run_space.apt_ini_block(BENCH))
    twice = run_space.splice_ini(once, run_space.apt_ini_block(BENCH))
    assert once == twice and once.startswith(base)
    assert once.count(run_space.APT_INI_BEGIN) == 1


def test_splice_ini_rejects_hand_written_section():
    text = f"[{run_space.APT_SEQUENCE_SECTION}]\nSequenceStartDelay=5\n"
    with pytest.raises(run_space.StepError, match="손으로 쓴 곳"):
        run_space.splice_ini(text, run_space.apt_ini_block(BENCH))


def test_apt_command_runs_controller_offscreen(tmp_path):
    cmd = run_space.apt_command(
        tmp_path / "ue.exe", tmp_path / "p.uproject", "static", (1920, 1080), "sp25"
    )
    assert "-RenderOffscreen" in cmd and "-windowed" not in cmd
    assert "-gauntlet=AutomatedPlacedStaticCameraPerfTest" in cmd
    assert "-deterministic" not in cmd  # 실시간 재생
    exec_cmds = next(c for c in cmd if c.startswith("-ExecCmds="))
    assert "r.ScreenPercentage 25" in exec_cmds


def test_time_segments_bins_turn_and_settle():
    # 예열 0.5 s(10 ms × 50) 뒤 front_settle 0.5~1.5 s: 앞 0.5 s 50 ms, 뒤 0.5 s 10 ms
    frames = (
        [(10.0, 9.0, 0.0)] * 50 + [(50.0, 49.0, 0.0)] * 10 + [(10.0, 9.0, 0.0)] * 50
    )
    segs = {"warmup": [0.0, 0.5], "front_settle": [0.5, 1.5]}
    out = run_space.time_segments(_csv_profile(frames), segs)
    bins = out["front_settle"]["bins"]
    assert [b["t"] for b in bins] == [0.0, 0.5]
    # 프레임 시각은 끝 시각이라 경계 프레임 하나가 이웃 묶음으로 갈 수 있음
    assert bins[0]["fps"] < 25.0
    assert bins[1]["fps"] > 80.0
    assert "Lumen" in out["front_settle"]["passes"]  # GPU/Lumen 열


def test_time_segments_rejects_short_recording():
    with pytest.raises(ValueError, match="시퀀스"):
        run_space.time_segments(
            _csv_profile([(10.0, 10.0, 0.0)] * 5), {"a": [0.0, 2.0]}
        )


def test_match_outputs_by_suffix():
    names = [
        "++UE5_WindowsEditor__Sequence_R01.csv",
        "++UE5_WindowsEditor__Sequence_R02.csv",
        "++UE5+Release-5.7-CL-51494982_WindowsEditor__StaticCamera_R02_front.csv",  # 실제 이름(버전에 '.')
    ]
    assert run_space.match_outputs(names, ["R01", "R02"], "Sequence") == {
        "R01": names[0],
        "R02": names[1],
    }
    assert run_space.match_outputs(
        names, ["R02_front", "R01_front"], "StaticCamera"
    ) == {"R02_front": names[2]}
