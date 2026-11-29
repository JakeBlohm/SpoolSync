from __future__ import annotations

from pathlib import Path

from spoolsync.gcode import parse_gcode_usage

FIXTURES = Path(__file__).parent / "fixtures" / "gcode"


def _read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_orca_single():
    result = parse_gcode_usage(_read("orca_single.gcode"))
    assert result["grams"] == [12.3]
    assert result["types"] == ["PETG"]
    assert result["colours"] == ["#000000"]


def test_orca_multi():
    result = parse_gcode_usage(_read("orca_multi.gcode"))
    assert result["grams"] == [12.34, 0.0, 5.1, 0.0]
    assert result["types"] == ["PLA", "PLA", "PETG", "PLA"]
    assert result["colours"] == ["#FFFFFF", "#000000", "#E53935", "#1E88E5"]


def test_crealityprint_multi():
    result = parse_gcode_usage(_read("crealityprint_multi.gcode"))
    assert result["grams"] == [20.0, 8.0]


def test_no_usage():
    result = parse_gcode_usage(_read("no_usage.gcode"))
    assert result["grams"] is None
    assert result["types"] == []
    assert result["colours"] == []


def test_invalid_grams_value():
    result = parse_gcode_usage("; filament used [g] = abc")
    assert result["grams"] is None
    assert result["types"] == []
    assert result["colours"] == []


def test_empty_string():
    result = parse_gcode_usage("")
    assert result == {"grams": None, "types": [], "colours": [], "names": []}
