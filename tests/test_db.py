from __future__ import annotations

import sqlite3

from spoolsync.config import DEFAULTS, deep_merge, load_config, save_config
from spoolsync.db import MIGRATIONS, migrate


def test_migrate_idempotent(conn):
    assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == len(MIGRATIONS)

    migrate(conn)

    assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == len(MIGRATIONS)


def test_printers_row(conn):
    row = conn.execute("SELECT id, name FROM printers WHERE id=1").fetchone()
    assert row is not None
    assert row["name"] == "K2"


def test_slots_row(conn):
    row = conn.execute("SELECT printer_id, slot_no FROM slots WHERE printer_id=1 AND slot_no=0").fetchone()
    assert row is not None


def test_spool_id_starts_at_100(conn):
    conn.execute(
        """
        INSERT INTO spools (
            preset_id,
            colour_hex,
            remaining_g,
            initial_g,
            created_at
        ) VALUES (
            1,
            '#FFF',
            1000,
            1000,
            '2025-01-01T00:00:00'
        )
        """
    )
    conn.commit()

    row = conn.execute("SELECT id FROM spools ORDER BY id DESC LIMIT 1").fetchone()
    assert row is not None
    assert row[0] == 100


def test_load_config_missing(tmp_path):
    result = load_config(str(tmp_path / "nonexistent.yaml"))
    assert result == DEFAULTS


def test_load_config_partial(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text("printer:\n  host: x\n", encoding="utf-8")

    result = load_config(str(path))

    assert result["printer"]["adapter"] == "fake"
    assert result["printer"]["host"] == "x"


def test_save_load_roundtrip(tmp_path):
    path = tmp_path / "r.yaml"
    save_config(str(path), DEFAULTS)

    result = load_config(str(path))

    assert result == DEFAULTS


def test_deep_merge_nested():
    base = {"a": {"x": 1, "y": 2}, "b": 3}
    override = {"a": {"y": 99, "z": 4}, "c": 5}
    result = deep_merge(base, override)
    assert result == {"a": {"x": 1, "y": 99, "z": 4}, "b": 3, "c": 5}
    # original dicts unchanged
    assert base == {"a": {"x": 1, "y": 2}, "b": 3}
    assert override == {"a": {"y": 99, "z": 4}, "c": 5}


def test_deep_merge_empty_override():
    base = {"a": 1}
    assert deep_merge(base, {}) == {"a": 1}


def test_migration_3_fresh_columns(conn):
    assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == len(MIGRATIONS)

    assert conn.execute(
        "SELECT id, name, protection, sort, created_at FROM storage_groups"
    ).fetchall() == []
    assert conn.execute(
        "SELECT id, group_id, name, position, protection, spool_id, created_at FROM storage_slots"
    ).fetchall() == []
    assert conn.execute(
        "SELECT moisture, moisture_updated_at, dried_at, home_slot_id FROM spools"
    ).fetchall() == []
    assert conn.execute("SELECT moisture_rate FROM presets").fetchall() is not None
    assert conn.execute("SELECT box_meta FROM prints").fetchall() == []


def test_v2_db_migrates_to_v3(tmp_path):
    path = tmp_path / "v2.db"
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER)")

    conn.executescript(MIGRATIONS[0])
    conn.execute("INSERT INTO schema_version (version) VALUES (1)")
    conn.executescript(MIGRATIONS[1])
    conn.execute("INSERT INTO schema_version (version) VALUES (2)")

    conn.execute(
        """
        INSERT INTO presets (
            brand,
            material,
            name,
            density_g_cm3,
            spool_weight_g,
            cfs_material_code,
            cfs_vendor_code
        ) VALUES (
            'Test',
            'PLA',
            'Test PLA',
            1.24,
            20,
            '101001',
            'TEST'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO spools (
            preset_id,
            colour_hex,
            remaining_g,
            initial_g,
            created_at
        ) VALUES (
            1,
            '#FFF',
            1000,
            1000,
            '2025-01-01T00:00:00'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO prints (
            printer_id,
            filename,
            started_at,
            state
        ) VALUES (
            1,
            'old.gcode',
            '2025-01-01T00:00:00',
            'complete'
        )
        """
    )
    conn.commit()

    migrate(conn)

    assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == len(MIGRATIONS)

    spool = conn.execute(
        "SELECT id, remaining_g, moisture, moisture_updated_at, dried_at, home_slot_id FROM spools WHERE id = 100"
    ).fetchone()
    assert spool is not None
    assert spool["remaining_g"] == 1000
    assert spool["moisture"] == 0
    assert spool["moisture_updated_at"] is None
    assert spool["dried_at"] is None
    assert spool["home_slot_id"] is None

    print_row = conn.execute("SELECT box_meta FROM prints WHERE filename = 'old.gcode'").fetchone()
    assert print_row is not None
    assert print_row["box_meta"] == ""

    conn.close()
