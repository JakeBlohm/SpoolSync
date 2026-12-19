"""The camera player (site/js/camera.js) keeps playing smoothly when the stream has holes.

Plays a fake go2rtc MSE stream (an ffmpeg test clip, 30 fps, keyframe every 2 s) in headless Chromium through
tools/camera_check.js:
- leaving out 3 frames before every keyframe (holes): go2rtc's VideoRTC stalled at each one (about 9 fps here);
- with every frame's duration halved, so frames don't reach the next one, like the K2's feed: Chrome then keeps
  only keyframes unless the player rewrites the durations (0-0.5 fps before the fix, 0 fps on the real K2).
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
@pytest.mark.parametrize("extra, min_fps", [
    (["--drop-every", "60", "--drop-len", "3"], 24),  # 28.5 fps is everything that was sent
    (["--squash", "0.5", "--drop-every", "60", "--drop-len", "3"], 24),
    (["--squash", "1.5"], 26),  # frames overlapping the next one
    (["--burst", "1500"], 24),  # frames arriving in 1.5 s clumps: catch up by speed, don't seek (was 12.7 fps)
])
def test_camera_player_stays_smooth(tmp_path, extra, min_fps):
    clip = tmp_path / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30", "-t", "20",
         "-c:v", "libx264", "-profile:v", "high", "-level", "4.1", "-g", "60", "-bf", "0", "-pix_fmt", "yuv420p",
         "-movflags", "frag_every_frame+empty_moov+default_base_moof", str(clip)],
        check=True, timeout=120,
    )
    out = subprocess.run(
        ["node", "tools/camera_check.js", str(clip), "--seconds", "6", *extra],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["reconnects"] == 0
    assert result["fps"] >= min_fps, result


@pytest.mark.skipif(not _have_playwright(), reason="needs node + playwright + ffmpeg")
@pytest.mark.parametrize("rtc, warmup, mode", [
    ("peer", "3000", "webrtc"),  # go2rtc passes the K2's WebRTC on: plays it as WebRTC
    ("error", "3000", "mse"),  # go2rtc refuses the offer: MSE at once
    ("deaf", "14000", "mse"),  # answered but ICE never connects (away from home, port 8555 closed): MSE after 10 s
])
def test_camera_player_webrtc_first(tmp_path, rtc, warmup, mode):
    clip = tmp_path / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30", "-t", "30",
         "-c:v", "libx264", "-profile:v", "high", "-level", "4.1", "-g", "60", "-bf", "0", "-pix_fmt", "yuv420p",
         "-movflags", "frag_every_frame+empty_moov+default_base_moof", str(clip)],
        check=True, timeout=120,
    )
    out = subprocess.run(
        ["node", "tools/camera_check.js", str(clip), "--seconds", "4", "--rtc", rtc, "--warmup", warmup],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["mode"] == mode, result
    assert result["fps"] >= 24, result
