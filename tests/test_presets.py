from __future__ import annotations

from pathlib import Path

from spoolsync.presets_seed import PRESETS, seed_presets


def _spec_preset_rows() -> list[list[str]]:
    spec_path = Path(__file__).parent.parent / ("SPEC" + ".md")
    rows = []
    for line in spec_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("- preset |"):
            rows.append([part.strip() for part in line.split("|")])
    return rows


def test_spec_rows_match_presets():
    rows = _spec_preset_rows()

    assert len(rows) == 16
    assert len(PRESETS) == 16

    for row, preset in zip(rows, PRESETS):
        assert row[2] == preset["brand"]
        assert row[3] == preset["material"]
        assert row[4] == preset["name"]
        assert row[5] == preset["colour_hex"]
        assert float(row[6]) == float(preset["density_g_cm3"])
        assert float(row[7]) == float(preset["net_weight_g"])
        assert float(row[8]) == float(preset["spool_weight_g"])
        assert float(row[9]) == float(preset["nozzle_temp"])
        assert float(row[10]) == float(preset["bed_temp"])
        assert row[11] == preset["cfs_material_code"]
        assert row[12] == preset["cfs_vendor_code"]


def test_seed_presets_twice(conn):
    seed_presets(conn)
    seed_presets(conn)

    count = conn.execute("SELECT COUNT(*) FROM presets").fetchone()[0]
    assert count == 16
