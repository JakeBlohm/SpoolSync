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
    assert result == {"grams": None, "types": [], "colours": [], "names": [], "purge_g": []}


def test_k2_purge_is_added_to_the_slicers_grams():
    """The K2 purges into its chute at each CFS swap; Orca's grams leave that out (Jake, 30 Nov)."""
    from spoolsync.gcode import estimate_purge

    tail = """; filament used [g] = 50.00, 0.00, 10.00
; filament_type = PLA;PLA;PLA
; filament_colour = #FFFFFF;#00FF00;#000000
; flush_volumes_matrix = 0,100,200,100,0,100,300,100,0
; filament_density = 1.24;1.24;1.00
; enable_prime_tower = 1
; purge_in_prime_tower = 0
; total filament change = 10
"""
    u = parse_gcode_usage(tail)
    # 10 changes over the 2 used filaments: 5 loads each. Into #0 from #2: 300 mm³; into #2 from #0: 200 mm³
    assert u["purge_g"] == [round(5 * 300 / 1000 * 1.24, 2), 0.0, round(5 * 200 / 1000 * 1.0, 2)]
    assert u["grams"] == [51.86, 0.0, 11.0]
    # purged into a prime tower: already in Orca's grams
    assert estimate_purge(tail.replace("purge_in_prime_tower = 0", "purge_in_prime_tower = 1"), [50, 0, 10]) == []
    # single colour / no changes: nothing to add
    assert estimate_purge(tail.replace("total filament change = 10", "total filament change = 0"), [50, 0, 10]) == []
