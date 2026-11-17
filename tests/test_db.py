from __future__ import annotations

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
