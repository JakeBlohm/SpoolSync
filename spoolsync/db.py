from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS = [
    """
    CREATE TABLE presets (id INTEGER PRIMARY KEY AUTOINCREMENT, brand TEXT NOT NULL, material TEXT NOT NULL,
      name TEXT NOT NULL, colour_hex TEXT NOT NULL DEFAULT '#FFFFFF', density_g_cm3 REAL NOT NULL,
      diameter_mm REAL NOT NULL DEFAULT 1.75, net_weight_g REAL NOT NULL DEFAULT 1000, spool_weight_g REAL NOT NULL,
      nozzle_temp INTEGER, bed_temp INTEGER, cfs_material_code TEXT NOT NULL, cfs_vendor_code TEXT NOT NULL);
    CREATE TABLE spools (id INTEGER PRIMARY KEY AUTOINCREMENT, preset_id INTEGER NOT NULL REFERENCES presets(id),
      colour_hex TEXT NOT NULL, colour_name TEXT NOT NULL DEFAULT '', tag_uid TEXT, remaining_g REAL NOT NULL,
      initial_g REAL NOT NULL, low_threshold_g REAL NOT NULL DEFAULT 100, opened_at TEXT, location TEXT NOT NULL DEFAULT '',
      archived INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
    CREATE TABLE printers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, host TEXT NOT NULL DEFAULT '',
      moonraker_port INTEGER NOT NULL DEFAULT 0, go2rtc_stream TEXT NOT NULL DEFAULT '');
    CREATE TABLE slots (printer_id INTEGER NOT NULL, slot_no INTEGER NOT NULL, spool_id INTEGER REFERENCES spools(id),
      tag_seen TEXT NOT NULL DEFAULT '', present INTEGER NOT NULL DEFAULT 0, material_code TEXT NOT NULL DEFAULT '',
      colour_hex TEXT NOT NULL DEFAULT '', updated_at TEXT, PRIMARY KEY (printer_id, slot_no));
    CREATE TABLE prints (id INTEGER PRIMARY KEY AUTOINCREMENT, printer_id INTEGER NOT NULL DEFAULT 1, filename TEXT NOT NULL,
      started_at TEXT NOT NULL, ended_at TEXT, state TEXT NOT NULL, progress REAL NOT NULL DEFAULT 0,
      estimated INTEGER NOT NULL DEFAULT 0, usage_known INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE usage (id INTEGER PRIMARY KEY AUTOINCREMENT, print_id INTEGER REFERENCES prints(id),
      spool_id INTEGER NOT NULL REFERENCES spools(id), slot_no INTEGER, grams REAL NOT NULL,
      source TEXT NOT NULL CHECK (source IN ('gcode','partial','manual')), created_at TEXT NOT NULL);
    INSERT INTO printers (id, name) VALUES (1, 'K2');
    INSERT INTO slots (printer_id, slot_no) VALUES (1, 0);
    INSERT INTO sqlite_sequence (name, seq) VALUES ('spools', 99);
    """
    ,
    """
    ALTER TABLE presets ADD COLUMN cfs_verified INTEGER NOT NULL DEFAULT 0;
    UPDATE presets SET cfs_verified = 1 WHERE cfs_material_code IN ('101001', '106002');
    """
    ,
    """
    CREATE TABLE storage_groups (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
      protection TEXT NOT NULL DEFAULT 'exposed' CHECK (protection IN ('drying','sealed','container','exposed')),
      sort INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
    CREATE TABLE storage_slots (id INTEGER PRIMARY KEY AUTOINCREMENT,
      group_id INTEGER REFERENCES storage_groups(id) ON DELETE CASCADE,
      name TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 1,
      protection TEXT CHECK (protection IS NULL OR protection IN ('drying','sealed','container','exposed')),
      spool_id INTEGER UNIQUE REFERENCES spools(id), created_at TEXT NOT NULL);
    ALTER TABLE spools ADD COLUMN home_slot_id INTEGER REFERENCES storage_slots(id);
    ALTER TABLE spools ADD COLUMN moisture REAL NOT NULL DEFAULT 0;
    ALTER TABLE spools ADD COLUMN moisture_updated_at TEXT;
    ALTER TABLE spools ADD COLUMN dried_at TEXT;
    ALTER TABLE presets ADD COLUMN moisture_rate REAL;
    ALTER TABLE prints ADD COLUMN box_meta TEXT NOT NULL DEFAULT '';
    """
    ,
    """
    ALTER TABLE storage_groups ADD COLUMN slotless INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE storage_groups ADD COLUMN print_from INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE storage_groups ADD COLUMN materials TEXT NOT NULL DEFAULT '';
    ALTER TABLE storage_groups ADD COLUMN required_for TEXT NOT NULL DEFAULT '';
    ALTER TABLE storage_slots ADD COLUMN print_from INTEGER;
    ALTER TABLE storage_slots ADD COLUMN materials TEXT;
    ALTER TABLE storage_slots ADD COLUMN required_for TEXT;
    """
    ,
    """
    ALTER TABLE spools ADD COLUMN empty_spool_g REAL;
    """
    ,
    """
    ALTER TABLE spools ADD COLUMN finish TEXT NOT NULL DEFAULT '';
    """
    ,
    """
    ALTER TABLE presets ADD COLUMN catalog_key TEXT NOT NULL DEFAULT '';
    CREATE TABLE preset_colours (id INTEGER PRIMARY KEY AUTOINCREMENT,
      preset_id INTEGER NOT NULL REFERENCES presets(id) ON DELETE CASCADE,
      name TEXT NOT NULL, hex TEXT NOT NULL, finish TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
    """
    ,
    """
    ALTER TABLE presets ADD COLUMN orca TEXT NOT NULL DEFAULT '';
    """
    ,
    """
    -- CFS codes: unchecked guesses become Automatic (Creality's real list, cfs_codes.py);
    -- the old seeded TPU (100008 = PA) and ASA (100005 = TPU) codes were wrong.
    UPDATE presets SET cfs_material_code = '', cfs_vendor_code = '' WHERE cfs_verified = 0;
    """
    ,
    """
    CREATE TABLE timelapses (id INTEGER PRIMARY KEY AUTOINCREMENT, remote_name TEXT NOT NULL UNIQUE,
      file TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0, recorded_at TEXT, copied_at TEXT NOT NULL,
      print_id INTEGER REFERENCES prints(id));
    """
    ,
    """
    -- Temperatures for one colour of a preset (blank = the preset's). Colour = hex (upper case)
    -- + name (lower case, trimmed), the same key spools and Orca profiles are grouped by.
    CREATE TABLE preset_colour_temps (id INTEGER PRIMARY KEY AUTOINCREMENT,
      preset_id INTEGER NOT NULL REFERENCES presets(id) ON DELETE CASCADE,
      colour_hex TEXT NOT NULL, colour_name TEXT NOT NULL DEFAULT '',
      nozzle_temp INTEGER, bed_temp INTEGER,
      UNIQUE (preset_id, colour_hex, colour_name));
    """
    ,
    """
    -- a colour can also override any of the preset's Orca settings (JSON, same keys)
    ALTER TABLE preset_colour_temps ADD COLUMN orca TEXT NOT NULL DEFAULT '';
    """
    ,
    """
    -- multi-colour filament: style '' (solid) / dual (two-tone, side by side) / gradient
    -- (changes along the spool) / multi (rainbow, misc); hexes = every colour, first = colour_hex.
    -- The old 'rainbow' finish becomes the multi style.
    ALTER TABLE spools ADD COLUMN colour_style TEXT NOT NULL DEFAULT '';
    ALTER TABLE spools ADD COLUMN colour_hexes TEXT NOT NULL DEFAULT '';
    ALTER TABLE preset_colours ADD COLUMN style TEXT NOT NULL DEFAULT '';
    ALTER TABLE preset_colours ADD COLUMN hexes TEXT NOT NULL DEFAULT '';
    UPDATE spools SET colour_style = 'multi', finish = '' WHERE finish = 'rainbow';
    UPDATE preset_colours SET style = 'multi', finish = '' WHERE finish = 'rainbow';
    """
    ,
    """
    -- hours a dryer takes from "needs drying" to dry (blank = the material's default)
    ALTER TABLE presets ADD COLUMN dry_hours REAL;
    """
    ,
    """
    -- the usage tracker's state for a running print, so a restart (e.g. Update mid-print) resumes it
    ALTER TABLE prints ADD COLUMN engine_state TEXT;
    """
    ,
    """
    -- the spool that last left a CFS slot without going anywhere (taken out): when the next
    -- spool put in that slot came from storage, this one goes into the place it left (a swap)
    ALTER TABLE slots ADD COLUMN left_spool_id INTEGER;
    """
]


def migrate(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER)")
    current = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]

    for index, script in enumerate(MIGRATIONS, start=1):
        if index > current:
            conn.executescript(script)
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (index,))

    conn.commit()


def connect(path: str | Path) -> sqlite3.Connection:
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    migrate(conn)
    from spoolsync.storage import fix_double_places
    fix_double_places(conn)
    return conn
