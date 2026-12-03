from __future__ import annotations

from pathlib import Path

import yaml

from spoolsync.config import DEFAULTS, camera_parts, load_config


def test_config_yaml_matches_defaults():
    config_path = Path(__file__).resolve().parents[1] / "config.yaml"
    with config_path.open("r", encoding="utf-8") as f:
        loaded = yaml.safe_load(f)

    assert loaded == DEFAULTS


def test_defaults_match_spec():
    assert DEFAULTS["demo"] is True
    assert DEFAULTS["database"]["path"] == "data/spoolsync.db"
    assert DEFAULTS["printer"] == {
        "adapter": "fake",
        "host": "",
        "port": 0,
        "poll_seconds": 5,
        "creality_link": "auto",
        "creality_port": 9999,
    }
    assert DEFAULTS["spools"] == {
        "low_threshold_g": 100,
        "archive_at_g": 5,
        "currency": "£",
        "default_cost_per_kg": 0,
    }
    assert DEFAULTS["api"]["token"] == ""
    assert DEFAULTS["camera"]["go2rtc_url"] == ""
    assert DEFAULTS["orca_proxy"]["enabled"] is False


def test_load_config_missing_returns_copy(tmp_path):
    loaded = load_config(str(tmp_path / "missing.yaml"))

    assert loaded == DEFAULTS
    assert loaded is not DEFAULTS

    loaded["demo"] = False
    loaded["database"]["path"] = "mutated.db"
    loaded["printer"]["host"] = "mutated"

    assert DEFAULTS["demo"] is True
    assert DEFAULTS["database"]["path"] == "data/spoolsync.db"
    assert DEFAULTS["printer"]["host"] == ""


def test_camera_parts_derived_from_go2rtc_url():
    cfg = {"camera": {"go2rtc_url": "/rtc/stream.html?src=k2&mode=mse"}}
    assert camera_parts(cfg) == ("/rtc", "k2")


def test_camera_parts_explicit_base_stream_win():
    cfg = {
        "camera": {
            "go2rtc_base": "/base/",
            "stream": "cam1",
            "go2rtc_url": "/other/stream.html?src=other",
        }
    }
    assert camera_parts(cfg) == ("/base", "cam1")


def test_camera_parts_empty_camera_section():
    assert camera_parts({"camera": {}}) is None


def test_camera_parts_go2rtc_url_not_matching():
    cfg = {"camera": {"go2rtc_url": "/rtc/stream.html?name=k2"}}
    assert camera_parts(cfg) is None
