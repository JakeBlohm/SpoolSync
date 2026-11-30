"""3D G-code preview (SPEC 19): the browser-side parser (site/js/gcode_parse.js, run in node), the
/api/files/gcode download and the print position the live view follows."""
from __future__ import annotations

import gzip
import json
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from spoolsync.demo import DEMO_GCODE, demo_gcode
from spoolsync.printer.adapter import PrinterSnapshot
from spoolsync.printer.moonraker import MoonrakerAdapter

ROOT = Path(__file__).resolve().parent.parent
PARSER = ROOT / "site" / "js" / "gcode_parse.js"

NODE_RUNNER = r"""
const fs = require("fs"), vm = require("vm");
const ctx = { TextEncoder }; ctx.globalThis = ctx; vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const job = JSON.parse(fs.readFileSync(0, "utf8"));
const P = ctx.GcodeParser;
const out = job.cases.map((c) => {
  const r = P.parse(c.text, c.chunk || 0);
  const tools = {}; for (let i = 0; i < r.n; i++) tools[r.attr[i * 4]] = (tools[r.attr[i * 4]] || 0) + 1;
  return { n: r.n, layers: r.layerStart.length - 1, layerStart: Array.from(r.layerStart), layerZ: Array.from(r.layerZ),
    pos: Array.from(r.pos), offs: Array.from(r.offs), tools, colours: r.colours, types: r.types,
    features: r.features, bed: r.bed, bytes: r.bytes, lineWidth: r.lineWidth,
    objects: r.objects, parts: Array.from({ length: r.n }, (_, i) => r.attr[i * 4 + 2]),
    segAt: (c.at || []).map((o) => P.segmentAt(r.offs, r.n, o)),
    layerOf: (c.layerOf || []).map((s) => P.layerOf(r.layerStart, s)) };
});
process.stdout.write(JSON.stringify(out));
"""


def run_parser(*cases: dict) -> list[dict]:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    res = subprocess.run([node, "-e", NODE_RUNNER, str(PARSER)], input=json.dumps({"cases": list(cases)}),
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def test_demo_file_layers_tools_colours_and_chunking():
    text = demo_gcode()
    whole, tiny = run_parser({"text": text}, {"text": text, "chunk": 7})
    assert whole["layers"] == 60
    assert whole["layerZ"][0] == pytest.approx(0.2)   # the purge line joins layer 1, at its height
    assert whole["layerZ"][-1] == pytest.approx(12.0)
    assert set(whole["tools"]) == {"0", "1"}
    assert whole["colours"] == ["#22B8CF", "#F4A261"]
    assert whole["types"] == ["PLA", "PETG"]
    assert "Outer wall" in whole["features"] and "Sparse infill" in whole["features"]
    assert whole["bed"] == [0, 0, 260, 260]
    assert whole["bytes"] == len(text.encode())
    # a line split across chunks parses the same
    assert tiny["n"] == whole["n"] and tiny["pos"] == whole["pos"] and tiny["offs"] == whole["offs"]


def test_offsets_point_at_their_lines_and_find_the_print_position():
    text = "M83\nG1 Z0.2\n;LAYER_CHANGE\nG1 X10 Y0 E1\nG1 X10 Y10 E1\n;LAYER_CHANGE\nG1 Z0.4\nG1 X0 Y10 E1\n"
    data = text.encode()
    second = data.index(b"G1 X10 Y10")
    third = data.index(b"G1 X0 Y10")
    (r,) = run_parser({"text": text, "at": [0, second, second + 1, third + 3, len(data)], "layerOf": [0, 1, 2]})
    assert r["n"] == 3
    assert r["offs"] == [data.index(b"G1 X10 Y0"), second, third]
    # the printer has read up to `offset` bytes: segments whose line starts before it are done
    assert r["segAt"] == [-1, 0, 1, 2, 2]
    assert r["layers"] == 2 and r["layerOf"] == [0, 0, 1]


def test_absolute_extrusion_g92_and_relative_moves():
    text = "\n".join([
        "G90", "M82", "G92 E0",
        "G1 X0 Y0 Z0.2 F3000",
        "G1 X10 E1",          # extrudes
        "G1 E0.2",            # retract: no segment
        "G1 X20 E0.2",        # travel (E unchanged)
        "G1 E1",              # prime
        "G1 X30 E2",          # extrudes
        "G92 E0",
        "G1 X40 E0.5",        # extrudes after the reset
        "G91",
        "G1 X5 Y5 E0.3",      # relative move, relative E
        "",
    ])
    (r,) = run_parser({"text": text})
    assert r["n"] == 4
    segs = [r["pos"][i * 6:(i + 1) * 6] for i in range(r["n"])]
    assert segs[0][:2] == [0, 0] and segs[0][3:5] == [10, 0]
    assert segs[1][:2] == [20, 0] and segs[1][3:5] == [30, 0]
    assert segs[2][3:5] == [40, 0]
    assert segs[3][3:5] == [45, 5]


def test_arcs_follow_the_circle():
    # both around the centre (10, 0), radius 10, starting at (0, 0)
    ccw, cw = run_parser({"text": "M83\nG1 X0 Y0 Z0.2\nG3 X10 Y10 I10 J0 E1\n"},
                         {"text": "M83\nG1 X0 Y0 Z0.2\nG2 X20 Y0 I10 J0 E1\n"})
    for r in (ccw, cw):
        assert r["n"] > 8
        pts = [(r["pos"][i * 6 + 3], r["pos"][i * 6 + 4]) for i in range(r["n"])]
        for x, y in pts:
            assert ((x - 10) ** 2 + y ** 2) ** 0.5 == pytest.approx(10, abs=1e-3)
        r["pts"] = pts
    # G3 (counter-clockwise) to (10, 10) goes the long way: down through y = -10 and out to x = 20
    assert min(y for _, y in ccw["pts"]) == pytest.approx(-10, abs=0.05)
    assert ccw["pts"][-1] == pytest.approx((10, 10))
    # G2 (clockwise) to (20, 0) goes over the top
    assert max(y for _, y in cw["pts"]) == pytest.approx(10, abs=0.05)
    assert cw["pts"][-1] == pytest.approx((20, 0))


def test_layers_from_height_when_the_file_has_no_layer_comments():
    text = "M83\nG1 Z0.2\nG1 X10 E1\nG1 Z0.6\nG1 X0 E1\nG1 Z0.4 ; z hop down? no: lower again\nG1 X10 E1\nG1 Z0.8\nG1 X0 E1\n"
    (r,) = run_parser({"text": text})
    assert r["layers"] == 3  # 0.2, 0.6, (0.4 stays in the 0.6 layer: small drop), 0.8


def test_tool_changes_and_feature_types():
    text = "M83\n;TYPE:Outer wall\nT0\nG1 X10 E1\nT2\n;TYPE:Support\nG1 X20 E1\n; filament_colour = #FF0000;#00FF00;#0000FF\n"
    (r,) = run_parser({"text": text})
    assert r["tools"] == {"0": 1, "2": 1}
    assert r["colours"] == ["#FF0000", "#00FF00", "#0000FF"]
    assert r["features"] == ["Other", "Outer wall", "Support"]


# ---- server -------------------------------------------------------------------------------------

def test_gcode_endpoint_gzips_and_reports_the_real_size(demo_client):
    raw = demo_gcode().encode()
    r = demo_client.get("/api/files/gcode", params={"path": DEMO_GCODE, "v": "1-2"},
                        headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.content == raw  # httpx undoes the gzip
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["x-gcode-size"] == str(len(raw))
    assert "max-age" in r.headers["cache-control"]

    r = demo_client.get("/api/files/gcode", params={"path": DEMO_GCODE}, headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in r.headers
    assert r.headers["cache-control"] == "no-cache"
    assert r.content == raw

    assert demo_client.get("/api/files/gcode", params={"path": "nope.gcode"}).status_code == 404


def test_demo_file_has_a_thumbnail(demo_client):
    r = demo_client.get("/api/files/thumb", params={"path": DEMO_GCODE})
    assert r.status_code == 200 and r.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_printer_job_carries_the_file_position(client):
    client.app.state.watcher.last_snapshot = PrinterSnapshot(
        connected=True, state="printing", filename="a/b.gcode", progress=0.5,
        file_position=1234, file_size=2468, current_layer=7, total_layer=90)
    job = client.get("/api/printer").json()["job"]
    assert job["file_position"] == 1234 and job["file_size"] == 2468
    assert job["current_layer"] == 7 and job["total_layer"] == 90


def test_moonraker_snapshot_reads_file_position_and_layer_info():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"result": {"status": {
            "print_stats": {"state": "printing", "filename": "x.gcode", "info": {"current_layer": 12, "total_layer": None}},
            "virtual_sdcard": {"progress": 0.4, "file_position": 4000, "file_size": 10000},
            "box": None}}})

    adapter = MoonrakerAdapter("127.0.0.1", 4408, client=httpx.Client(transport=httpx.MockTransport(handler)))
    snap = adapter.get_snapshot()
    assert snap.file_position == 4000 and snap.file_size == 10000
    assert snap.current_layer == 12 and snap.total_layer == 0


# ---- parts (exclude_object) ------------------------------------------------------------------------

def test_parser_reads_labelled_parts():
    (r,) = run_parser({"text": demo_gcode()})
    names = [o["name"] for o in r["objects"][1:]]
    assert r["objects"][0] is None
    assert names == ["Box_id_0_copy_0", "Peg_id_1_copy_0"]
    box, peg = r["objects"][1], r["objects"][2]
    assert box["center"] == [130, 130] and peg["polygon"][0] == [192, 62]
    assert peg["min"][0] == pytest.approx(193, abs=0.1) and peg["max"][0] == pytest.approx(207, abs=0.1)
    assert peg["max"][2] == pytest.approx(12.0)
    assert set(r["parts"]) == {0, 1, 2}  # the purge line belongs to no part
    assert r["parts"][0] == 0


def _printing_with_parts(client, excluded=()):
    adapter = client.app.state.adapter
    adapter.status = {
        "print_stats": {"state": "printing"},
        "exclude_object": {
            "objects": [{"name": "BOX_ID_0_COPY_0", "center": [130, 130]}, {"name": "PEG_ID_1_COPY_0", "center": [200, 70]}],
            "excluded_objects": list(excluded), "current_object": "BOX_ID_0_COPY_0"},
    }
    return adapter


def test_print_objects_lists_parts(client):
    _printing_with_parts(client, excluded=["PEG_ID_1_COPY_0"])
    r = client.get("/api/print/objects").json()
    assert r["supported"] is True and r["state"] == "printing"
    assert [(o["name"], o["excluded"], o["current"]) for o in r["objects"]] == [
        ("BOX_ID_0_COPY_0", False, True), ("PEG_ID_1_COPY_0", True, False)]


def test_print_objects_without_exclude_object(client):
    client.app.state.adapter.status = {"print_stats": {"state": "printing"}}
    r = client.get("/api/print/objects").json()
    assert r["supported"] is False and r["reason"]


def test_skip_a_part_sends_exclude_object(client):
    adapter = _printing_with_parts(client)
    r = client.post("/api/print/exclude", json={"name": "peg_id_1_copy_0"})
    assert r.status_code == 200 and r.json()["already"] is False
    assert adapter.gcode_log[-1] == "EXCLUDE_OBJECT NAME=PEG_ID_1_COPY_0"
    # again: nothing sent
    n = len(adapter.gcode_log)
    assert client.post("/api/print/exclude", json={"name": "PEG_ID_1_COPY_0"}).json()["already"] is True
    assert len(adapter.gcode_log) == n
    # the last part left can't be skipped (that's a cancel)
    r = client.post("/api/print/exclude", json={"name": "BOX_ID_0_COPY_0"})
    assert r.status_code == 409 and "last part" in r.json()["detail"]


@pytest.mark.parametrize("name,code", [("NOPE", 404), ("BOX ID; M112", 400), ("A\nM112", 400), ("", 400)])
def test_skip_refuses_unknown_or_unsafe_names(client, name, code):
    adapter = _printing_with_parts(client)
    assert client.post("/api/print/exclude", json={"name": name}).status_code == code
    assert not any(g.startswith("EXCLUDE_OBJECT") for g in adapter.gcode_log)


def test_skip_needs_a_running_print(client):
    adapter = _printing_with_parts(client)
    adapter.status["print_stats"]["state"] = "complete"
    r = client.post("/api/print/exclude", json={"name": "PEG_ID_1_COPY_0"})
    assert r.status_code == 409
    assert not any(g.startswith("EXCLUDE_OBJECT") for g in adapter.gcode_log)
