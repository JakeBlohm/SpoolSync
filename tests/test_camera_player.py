"""The camera player (site/js/camera.js) keeps playing smoothly when the stream has holes.

Plays a fake go2rtc MSE stream (an ffmpeg test clip, 30 fps, keyframe every 2 s) in headless Chromium through
tools/camera_check.js, leaving out 3 frames before every keyframe. go2rtc's own VideoRTC player stalled at each
hole (about 9 fps here and 0.1 fps on the real K2 once its watchdog kept reconnecting).
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _have_playwright() -> bool:
    if not shutil.which("node") or not shutil.which("ffmpeg"):
        return False
    probe = subprocess.run(["node", "-e", "require('playwright')"], capture_output=True, cwd=ROOT)
    return probe.returncode == 0


@pytest.mark.skipif(not _have_playwright(), reason="needs node + playwright + ffmpeg")
def test_camera_player_skips_holes_and_stays_live(tmp_path):
    clip = tmp_path / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30", "-t", "20",
         "-c:v", "libx264", "-profile:v", "high", "-level", "4.1", "-g", "60", "-bf", "0", "-pix_fmt", "yuv420p",
         "-movflags", "frag_every_frame+empty_moov+default_base_moof", str(clip)],
        check=True, timeout=120,
    )
    out = subprocess.run(
        ["node", "tools/camera_check.js", str(clip), "--seconds", "6", "--drop-every", "60", "--drop-len", "3"],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["reconnects"] == 0
    assert result["fps"] >= 24, result  # 28.5 fps is everything that was sent
