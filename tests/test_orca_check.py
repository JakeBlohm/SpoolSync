import importlib.util
from pathlib import Path

_MODULE_PATH = Path(__file__).resolve().parent.parent / "orca" / "spoolsync-check.py"
_spec = importlib.util.spec_from_file_location("spoolsync_check", _MODULE_PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

_SHORT_RESPONSE = {
    "ok": False,
    "slots": [
        {
            "slot_no": 2,
            "label": "1B",
            "needed_g": 180,
            "remaining_g": 120,
            "enough": False,
            "spool_label": "Sunlu PETG Black",
        }
    ],
}


def _write_gcode(tmp_path, text="; filament used [g] = 180.0\n"):
    path = tmp_path / "gcode.gcode"
    path.write_text(text, encoding="utf-8")
    return path


def _make_fake_post_json(response=None, *, raise_oserror=False, captured=None):
    def fake_post_json(url, payload, token):
        if captured is not None:
            captured.append(payload)
        if raise_oserror:
            raise OSError("conn refused")
        return response

    return fake_post_json


def test_short_slot_exit_1(tmp_path, capsys):
    gcode = _write_gcode(tmp_path)
    fake = _make_fake_post_json(response=_SHORT_RESPONSE)

    exit_code = mod.main([str(gcode), "--server", "http://x"], post_json=fake)
    err = capsys.readouterr().err

    assert exit_code == 1
    assert "Slot 2 (Sunlu PETG Black) has 120 g, print needs 180 g" in err


def test_warn_only_exit_0(tmp_path, capsys):
    gcode = _write_gcode(tmp_path)
    fake = _make_fake_post_json(response=_SHORT_RESPONSE)

    exit_code = mod.main(
        [str(gcode), "--server", "http://x", "--warn-only"],
        post_json=fake,
    )
    err = capsys.readouterr().err

    assert exit_code == 0
    assert "WARNING" in err


def test_ok_true_exit_0(tmp_path, capsys):
    gcode = _write_gcode(tmp_path)
    fake = _make_fake_post_json(response={"ok": True, "slots": []})

    exit_code = mod.main([str(gcode), "--server", "http://x"], post_json=fake)
    out, err = capsys.readouterr()

    assert exit_code == 0
    assert out == ""
    assert err == ""


def test_oserror_silent(tmp_path, capsys):
    gcode = _write_gcode(tmp_path)
    fake = _make_fake_post_json(raise_oserror=True)

    exit_code = mod.main([str(gcode), "--server", "http://x"], post_json=fake)
    out, err = capsys.readouterr()

    assert exit_code == 0
    assert out == ""
    assert err == ""


def test_no_usage_exit_0_post_never_called(tmp_path):
    gcode = _write_gcode(tmp_path, text="G1 X10\n")

    def fake_post_json(url, payload, token):
        raise AssertionError("post_json should not be called")

    exit_code = mod.main([str(gcode), "--server", "http://x"], post_json=fake_post_json)

    assert exit_code == 0


def test_payload_grams(tmp_path):
    gcode = _write_gcode(tmp_path)
    captured = []
    fake = _make_fake_post_json(
        response={"ok": True, "slots": []},
        captured=captured,
    )

    exit_code = mod.main([str(gcode), "--server", "http://x"], post_json=fake)

    assert exit_code == 0
    assert captured == [{"grams": [180]}]


def test_parse_grams_orca_single():
    text = "; filament used [g] = 12.30\n"
    assert mod.parse_grams(text) == [12]


def test_parse_grams_orca_multi():
    text = "; filament used [g] = 12.34, 0.00, 5.10, 0.00\n"
    assert mod.parse_grams(text) == [12, 0, 5, 0]


def test_parse_grams_creality():
    text = "; total filament weight [g] : 20.00,8.00\n"
    assert mod.parse_grams(text) == [20, 8]


def test_parse_grams_no_usage():
    text = "G1 X10\n"
    assert mod.parse_grams(text) == []


def test_default_post_json():
    import json as _json
    from unittest.mock import patch, MagicMock

    mock_response = MagicMock()
    mock_response.read.return_value = _json.dumps({"ok": True}).encode("utf-8")
    mock_response.__enter__ = lambda s: s
    mock_response.__exit__ = MagicMock(return_value=False)

    with patch("urllib.request.urlopen", return_value=mock_response) as mock_urlopen:
        result = mod.default_post_json("http://x/api/check", {"grams": [10]}, None)

    assert result == {"ok": True}
    call_args = mock_urlopen.call_args
    request = call_args[0][0]
    assert request.get_method() == "POST"
    assert _json.loads(request.data) == {"grams": [10]}
