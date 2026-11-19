import json
import sys
import importlib.util
import urllib.parse
from pathlib import Path


def _load_probe():
    spec = importlib.util.spec_from_file_location(
        'probe_k2', Path(__file__).parent.parent / 'tools' / 'probe_k2.py'
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_fake_fetch(responses: dict):
    def fake(url, headers=None):
        return responses.get(url, (0, b''))
    return fake


def test_find_port_falls_back_to_4408():
    probe = _load_probe()
    responses = {
        'http://10.0.0.1:7125/server/info': (0, b''),
        'http://10.0.0.1:4408/server/info': (200, b'{"result": {}}'),
    }
    result = probe.find_port('10.0.0.1', make_fake_fetch(responses))
    assert result == 4408


def test_no_moonraker_returns_2():
    probe = _load_probe()
    responses = {
        'http://10.0.0.1:7125/server/info': (0, b''),
        'http://10.0.0.1:4408/server/info': (0, b''),
    }
    result = probe.main(
        ['10.0.0.1', '--out', '/tmp/should_not_exist'],
        fetch=make_fake_fetch(responses),
    )
    assert result == 2


def test_main_writes_files(tmp_path):
    probe = _load_probe()
    responses = {
        'http://10.0.0.1:7125/server/info': (
            200,
            b'{"result": {"klipper_path": "/klipper"}}',
        ),
        'http://10.0.0.1:7125/printer/objects/list': (
            200,
            b'["gcode_macro", "box"]',
        ),
        'http://10.0.0.1:7125/printer/objects/query?box&print_stats&virtual_sdcard': (
            200,
            json.dumps(
                {
                    'result': {
                        'eventtime': 1234.5,
                        'status': {
                            'box': {'state': 'connect', 'T1': {'state': 'connect'}},
                            'print_stats': {'state': 'standby', 'filename': ''},
                            'virtual_sdcard': {'progress': 0.0},
                        },
                    }
                }
            ).encode(),
        ),
        'http://10.0.0.1:7125/server/files/list?root=gcodes': (
            200,
            json.dumps(
                {
                    'result': [
                        {'path': 'test.gcode', 'modified': 1234.5},
                    ]
                }
            ).encode(),
        ),
        'http://10.0.0.1:7125/server/files/gcodes/test.gcode': (
            206,
            b'G28\nG1 X10\n' * 100,
        ),
    }
    result = probe.main(
        ['10.0.0.1', '--out', str(tmp_path)],
        fetch=make_fake_fetch(responses),
    )
    assert result == 0
    assert (tmp_path / 'box.json').exists()
    assert (tmp_path / 'gcode_head.txt').exists()
    assert (tmp_path / 'summary.txt').exists()
    summary = (tmp_path / 'summary.txt').read_text(encoding='utf-8')
    assert 'box: 1 unit(s) connected' in summary
    assert 'filename: test.gcode' in summary


def test_main_reports_box_missing(tmp_path):
    probe = _load_probe()
    responses = {
        'http://10.0.0.1:7125/server/info': (
            200,
            b'{"result": {}}',
        ),
        'http://10.0.0.1:7125/printer/objects/list': (
            200,
            b'[]',
        ),
        'http://10.0.0.1:7125/printer/objects/query?box&print_stats&virtual_sdcard': (
            200,
            json.dumps(
                {
                    'result': {
                        'eventtime': 1234.5,
                        'status': {
                            'print_stats': {'state': 'standby', 'filename': 'a.gcode'},
                            'virtual_sdcard': {'progress': 0.0},
                        },
                    }
                }
            ).encode(),
        ),
        'http://10.0.0.1:7125/server/files/gcodes/a.gcode': (
            206,
            b'G28\n',
        ),
    }
    result = probe.main(
        ['10.0.0.1', '--out', str(tmp_path)],
        fetch=make_fake_fetch(responses),
    )
    assert result == 0
    summary = (tmp_path / 'summary.txt').read_text(encoding='utf-8')
    assert 'box: missing' in summary


def test_gcode_url_encodes_spaces(tmp_path):
    probe = _load_probe()
    filename = "Jess/120 Pen Holder/120 Pen box main.gcode"
    encoded = urllib.parse.quote(filename, safe="/")
    requested = []

    def fake(url, headers=None):
        requested.append(url)
        if url.endswith("/server/info"):
            return 200, b'{"result": {}}'
        if url.endswith("/printer/objects/list"):
            return 200, b"[]"
        if url.endswith("/printer/objects/query?box&print_stats&virtual_sdcard"):
            return (
                200,
                json.dumps(
                    {
                        "result": {
                            "status": {
                                "print_stats": {"state": "standby", "filename": filename},
                                "virtual_sdcard": {"progress": 0.0},
                            }
                        }
                    }
                ).encode(),
            )
        if url == f"http://10.0.0.1:7125/server/files/gcodes/{encoded}":
            return 206, b"G28\n"
        return 0, b""

    result = probe.main(["10.0.0.1", "--out", str(tmp_path)], fetch=fake)
    assert result == 0
    assert any("%20" in url for url in requested)
    assert f"http://10.0.0.1:7125/server/files/gcodes/{encoded}" in requested


def test_main_reports_real_no_cfs_disconnected(tmp_path):
    probe = _load_probe()
    fixture = Path(__file__).parent / "fixtures" / "real" / "k2_box_no_cfs.json"
    with open(fixture, encoding="utf-8") as f:
        data = json.load(f)

    responses = {
        "http://10.0.0.1:7125/server/info": (200, b'{"result": {}}'),
        "http://10.0.0.1:7125/printer/objects/list": (200, b"[]"),
        "http://10.0.0.1:7125/printer/objects/query?box&print_stats&virtual_sdcard": (
            200,
            json.dumps(data).encode(),
        ),
    }
    result = probe.main(
        ["10.0.0.1", "--out", str(tmp_path)],
        fetch=make_fake_fetch(responses),
    )
    assert result == 0
    summary = (tmp_path / "summary.txt").read_text(encoding="utf-8")
    assert "box: disconnected" in summary
