from __future__ import annotations

import pytest

from spoolsync.inventory import (
    apply_usage,
    archive_spool,
    create_preset,
    create_spool,
    get_preset,
    get_spool,
    list_presets,
    list_spools,
    spool_usage,
    update_spool,
    weigh_in,
)


def test_create_spool_defaults(conn):
    spool = create_spool(conn, 3)

    assert spool["id"] == 100
    assert spool["remaining_g"] == 1000.0
    assert spool["initial_g"] == 1000.0
    assert spool["colour_hex"] == "#000000"
    assert spool["serial"] == "000100"
    assert spool["label"] == "PETG · Sunlu"
    assert spool["preset_name"] == "Sunlu PETG"
    assert spool["archived"] is False
    assert spool["percent"] == 100


def test_create_spool_colour_name(conn):
    spool = create_spool(conn, 3, colour_name="Black")

    assert spool["label"] == "Black PETG · Sunlu"


def test_create_spool_unknown_preset(conn):
    with pytest.raises(ValueError, match="unknown preset"):
        create_spool(conn, 9999)


def test_get_spool(conn):
    spool = create_spool(conn, 3)

    assert get_spool(conn, spool["id"]) == spool
    assert get_spool(conn, 999999) is None


def test_list_spools_filters(conn):
    other_pla = create_preset(
        conn,
        {
            "name": "Other PLA",
            "brand": "Other",
            "material": "PLA",
            "colour_hex": "#FFFFFF",
            "net_weight_g": 1000,
            "spool_weight_g": 155,
        },
    )

    black = create_spool(conn, 3, colour_name="Black", remaining_g=500)
    white_petg = create_spool(conn, 3, colour_name="White", remaining_g=500)
    low_pla = create_spool(conn, other_pla["id"], colour_name="White", remaining_g=50)

    petg_ids = {spool["id"] for spool in list_spools(conn, material="PETG")}
    assert petg_ids == {black["id"], white_petg["id"]}

    sunlu_ids = {spool["id"] for spool in list_spools(conn, brand="Sunlu")}
    assert sunlu_ids == {black["id"], white_petg["id"]}

    low_ids = {spool["id"] for spool in list_spools(conn, low=True)}
    assert low_ids == {low_pla["id"]}

    q_ids = {spool["id"] for spool in list_spools(conn, q="black")}
    assert q_ids == {black["id"]}

    archive_spool(conn, low_pla["id"])

    visible_ids = {spool["id"] for spool in list_spools(conn, archived=False)}
    assert low_pla["id"] not in visible_ids
    assert black["id"] in visible_ids
    assert white_petg["id"] in visible_ids

    archived_ids = {spool["id"] for spool in list_spools(conn, archived=True)}
    assert archived_ids == {low_pla["id"]}


def test_update_spool_rejects_remaining_g(conn):
    spool = create_spool(conn, 3)

    with pytest.raises(ValueError):
        update_spool(conn, spool["id"], {"remaining_g": 500})


def test_apply_usage_basic(conn):
    spool = create_spool(conn, 3)

    result = apply_usage(conn, spool["id"], 12.5, "gcode")

    assert result["remaining_g"] == 987.5

    rows = spool_usage(conn, spool["id"])
    assert len(rows) == 1
    assert rows[0]["source"] == "gcode"
    assert rows[0]["grams"] == 12.5


def test_apply_usage_archives_at_threshold(conn):
    spool = create_spool(conn, 3)

    result = apply_usage(conn, spool["id"], 996.0, "gcode")

    assert result["remaining_g"] == 4.0
    assert result["archived"] is True


def test_weigh_in_deducts(conn):
    spool = create_spool(conn, 3)

    result = weigh_in(conn, spool["id"], 755)

    assert result["remaining_g"] == 600.0

    rows = spool_usage(conn, spool["id"])
    assert len(rows) == 1
    assert rows[0]["source"] == "manual"
    assert rows[0]["grams"] == 400.0


def test_weigh_in_above_current_adds_weight(conn):
    spool = create_spool(conn, 3)

    result = weigh_in(conn, spool["id"], 1255)

    assert result["remaining_g"] == 1100.0

    rows = spool_usage(conn, spool["id"])
    assert len(rows) == 1
    assert rows[0]["source"] == "manual"
    assert rows[0]["grams"] == -100.0


def _insert_test_slot(conn, spool_id: int, slot_no: int = 99) -> None:
    info = {row[1]: row for row in conn.execute("PRAGMA table_info(slots)")}
    values: dict = {}

    for name, row in info.items():
        # PRAGMA table_info row: (cid, name, type, notnull, dflt_value, pk)
        if name == "slot_no":
            values[name] = slot_no
        elif name == "spool_id":
            values[name] = spool_id
        elif name == "printer_id":
            values[name] = 1
        elif row[5]:
            continue
        elif row[4] is not None and not row[3]:
            continue
        else:
            type_text = (row[2] or "").upper()
            if "INT" in type_text:
                values[name] = 0
            elif "REAL" in type_text or "FLOA" in type_text or "DOUB" in type_text:
                values[name] = 0.0
            elif "BLOB" in type_text:
                values[name] = b""
            else:
                values[name] = ""

    if not values:
        return

    columns = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)
    with conn:
        conn.execute(
            f"INSERT OR REPLACE INTO slots ({columns}) VALUES ({placeholders})",
            tuple(values.values()),
        )


def test_archive_spool_clears_slots(conn):
    spool = create_spool(conn, 3)
    _insert_test_slot(conn, spool["id"])

    count = conn.execute(
        "SELECT COUNT(*) FROM slots WHERE spool_id = ?",
        (spool["id"],),
    ).fetchone()[0]
    assert count == 1

    archived = archive_spool(conn, spool["id"])

    assert archived is not None
    assert archived["archived"] is True

    count = conn.execute(
        "SELECT COUNT(*) FROM slots WHERE spool_id = ?",
        (spool["id"],),
    ).fetchone()[0]
    assert count == 0


def test_percent_and_low(conn):
    spool = create_spool(conn, 3)

    result = apply_usage(conn, spool["id"], 910.0, "manual")

    assert result["remaining_g"] == 90.0
    assert result["percent"] == 9
    assert result["low"] is True
    assert result["low_threshold_g"] == 100.0


def test_percent_uses_full_spool(conn):
    s = create_spool(conn, 3, remaining_g=640)

    assert s["initial_g"] == 640.0
    assert s["full_g"] == 1000.0

    s2 = apply_usage(conn, s["id"], 20, "manual")

    assert s2["percent"] == 62
    assert s2["full_g"] == 1000.0
    assert s2["initial_g"] == 640.0


def test_percent_capped(conn):
    s = create_spool(conn, 3, remaining_g=1100)

    assert s["percent"] == 100


def test_nice_name():
    from spoolsync.inventory import nice_name

    assert nice_name("Cherry Red", "PLA", "matte", "Sunlu") == "Cherry Red PLA Matte · Sunlu"
    assert nice_name("Silk Silver", "PLA", "silk", "GEEETECH") == "Silk Silver PLA · GEEETECH"
    assert nice_name("", "PETG", "", "") == "PETG"
