"""여닫이 카메라 영상 좌우 합성 테스트(실제 ffmpeg, imageio-ffmpeg).

기대값: 64×36 영상 두 개(30 fps, 1 s = 30장)를 좌우로 붙이면 128×36·30장(계획: 왼쪽 push, 오른쪽 pull).
"""

import subprocess
import sys
from pathlib import Path

import pytest

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
from lb_bench import video

imageio_ffmpeg = pytest.importorskip("imageio_ffmpeg")
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def _color_video(path: Path, color: str) -> Path:
    subprocess.run(
        [
            FFMPEG,
            "-nostdin",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=64x36:r=30:d=1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        timeout=60,
    )
    return path


@pytest.fixture
def pair(tmp_path):
    cams = tmp_path / "videos" / "cameras"
    cams.mkdir(parents=True)
    left = _color_video(cams / "open_D1_Left_push.mp4", "red")
    right = _color_video(cams / "open_D1_Left_pull.mp4", "blue")
    return video.Pair(
        "open_D1_Left", left, right, tmp_path / "videos" / "open_D1_Left.mp4"
    )


def _size(path: Path) -> tuple[int, int]:
    reader = imageio_ffmpeg.read_frames(str(path))
    meta = next(reader)
    reader.close()
    return tuple(meta["size"])


def test_compose_size_and_frames(pair):
    out = video.compose_all([pair], pair.out.parent, jobs=1)
    assert out["ok"] and out["rebuilt"] == 1 and out["skipped"] == 0, out
    assert _size(pair.out) == (128, 36)
    frames, _secs = imageio_ffmpeg.count_frames_and_secs(str(pair.out))
    assert frames == 30
    assert not pair.out.with_name(pair.out.name + ".tmp").exists()


def test_compose_incremental_and_force(pair):
    video.compose_all([pair], pair.out.parent, jobs=1)
    again = video.compose_all([pair], pair.out.parent, jobs=1)
    assert (again["rebuilt"], again["skipped"]) == (0, 1)
    forced = video.compose_all([pair], pair.out.parent, force=True, jobs=1)
    assert (forced["rebuilt"], forced["skipped"]) == (1, 0)
    # 입력이 바뀌면 다시 만듦
    _color_video(pair.right, "green")
    changed = video.compose_all([pair], pair.out.parent, jobs=1)
    assert changed["rebuilt"] == 1


def test_compose_failure_reported(tmp_path):
    bad = tmp_path / "bad_push.mp4"
    bad.write_bytes(b"not a video")
    p = video.Pair("bad", bad, bad, tmp_path / "bad.mp4")
    out = video.compose_all([p], tmp_path, jobs=1)
    assert out["ok"] is False and out["rebuilt"] == 0
    assert out["failed"][0]["name"] == "bad" and "ffmpeg" in out["failed"][0]["why"]
    assert not p.out.exists()


def test_missing_input_reported(tmp_path):
    p = video.Pair(
        "gone", tmp_path / "a.mp4", tmp_path / "b.mp4", tmp_path / "gone.mp4"
    )
    out = video.compose_all([p], tmp_path, jobs=1, ffmpeg="unused")
    assert out["ok"] is False and "입력 영상 없음" in out["failed"][0]["why"]


def test_pairs_from_report(tmp_path):
    cams = "C:/x/videos/cameras"
    report = {
        "sequences": {
            "LS_A_Bench_Open_D1_Left": {
                "opening": "D1",
                "cameras": {
                    "push": {"video": f"{cams}/open_D1_Left_push.mp4"},
                    "pull": {"video": f"{cams}/open_D1_Left_pull.mp4"},
                },
            },
            "LS_A_Bench_Open_D1_Right": {  # pull 영상 없음 → 빠짐(녹화가 이미 실패)
                "opening": "D1",
                "cameras": {"push": {"video": f"{cams}/open_D1_Right_push.mp4"}},
            },
            "LS_A_Bench_R01": {
                "cameras": {"turn": {"video": "C:/x/videos/R01_turn.mp4"}}
            },
        }
    }
    pairs = video.pairs_from_report(report, tmp_path)
    assert [p.name for p in pairs] == ["open_D1_Left"]
    assert pairs[0].left.name == "open_D1_Left_push.mp4"
    assert pairs[0].right.name == "open_D1_Left_pull.mp4"
    assert pairs[0].out == tmp_path / "open_D1_Left.mp4"


def test_compose_args_left_push_right_pull(tmp_path):
    args = video.compose_args("ffmpeg", Path("l.mp4"), Path("r.mp4"), Path("o.mp4"))
    assert args[args.index("-i") + 1] == "l.mp4"
    assert "[0:v][1:v]hstack=inputs=2:shortest=1[v]" in args
    assert args[-1] == "o.mp4"
