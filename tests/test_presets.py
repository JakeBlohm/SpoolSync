from __future__ import annotations

import sqlite3
from pathlib import Path

from spoolsync import db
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


def test_seed_cfs_verified_flags(conn):
    rows = conn.execute("SELECT id, cfs_verified FROM presets ORDER BY id").fetchall()
    assert len(rows) == 16
    for row in rows:
        expected = 1 if row["id"] in (6, 7) else 0
        assert row["cfs_verified"] == expected


def test_migration2_backfills_verified(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(db.MIGRATIONS[0])
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER)")
    conn.execute("INSERT INTO schema_version (version) VALUES (1)")
    conn.execute(
        """
        INSERT INTO presets (
            brand,
            material,
            name,
            colour_hex,
            density_g_cm3,
            diameter_mm,
            net_weight_g,
            spool_weight_g,
            nozzle_temp,
            bed_temp,
            cfs_material_code,
            cfs_vendor_code
        ) VALUES (
            'Creality',
            'PLA',
            'Creality Hyper PLA',
            '#FFFFFF',
            1.24,
            1.75,
            1000,
            140,
            220,
            60,
            '101001',
            '0276'
        )
        """
    )
    conn.commit()

    db.migrate(conn)

    row = conn.execute(
        "SELECT cfs_verified FROM presets WHERE cfs_material_code = '101001'"
    ).fetchone()
    assert row["cfs_verified"] == 1

    version = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
    assert version == len(db.MIGRATIONS)
    conn.close()
