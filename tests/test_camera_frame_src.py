import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "site" / "js" / "dashboard_helpers.js"


def _run_js(code: str) -> str:
    source = HELPER.read_text(encoding="utf-8")
    script = "global.window = globalThis;\n" + source + "\n" + code
    result = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def test_camera_frame_src():
    code = r"""
const cases = [
  [{ camera_base: "/rtc", camera_stream: "k2" }, "/camera.html"],
  [{ camera_base: "/rtc", camera_stream: "k2", camera_url: "http://old" }, "/camera.html"],
  [{ camera_url: "http://old/stream.html" }, "http://old/stream.html"],
  [{ camera_base: "/rtc" }, ""],
  [{ camera_stream: "k2" }, ""],
  [{ camera_base: "", camera_stream: "k2" }, ""],
  [{ camera_base: "/rtc", camera_stream: "" }, ""],
  [{ camera_url: "" }, ""],
  [null, ""],
  [undefined, ""],
];
console.log(JSON.stringify(cases.map(([printer, expected]) => [window.DH.cameraFrameSrc(printer), expected])));
"""
    results = json.loads(_run_js(code))
    for actual, expected in results:
        assert actual == expected


def test_dashboard_uses_camera_frame_src():
    dashboard = (ROOT / "site" / "js" / "dashboard.js").read_text(encoding="utf-8")
    assert "cameraFrameSrc" in dashboard
    assert "const url = cameraFrameSrc(printer);" in dashboard
