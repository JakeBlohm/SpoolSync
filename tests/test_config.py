from __future__ import annotations

from pathlib import Path

import yaml

from spoolsync.config import DEFAULTS, load_config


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
    }
    assert DEFAULTS["spools"] == {
        "low_threshold_g": 100,
        "archive_at_g": 5,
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
