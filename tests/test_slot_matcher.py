from __future__ import annotations

import pytest

from spoolsync import inventory
from spoolsync.box import SlotReading
from spoolsync.slot_matcher import match_slot


@pytest.fixture
def matcher(conn):
    serial_spool = inventory.create_spool(
        conn,
        1,
        colour_hex="#123456",
        colour_name="Serial",
    )
    unique_spool = inventory.create_spool(
        conn,
        6,
        colour_hex="#FFFFFF",
        colour_name="White",
    )
    ambiguous_a = inventory.create_spool(
        conn,
        12,
        colour_hex="#FFFFFF",
        colour_name="White",
    )
    ambiguous_b = inventory.create_spool(
        conn,
        12,
        colour_hex="#FFFFFF",
        colour_name="White",
    )
    petg_spool = inventory.create_spool(
        conn,
        3,
        colour_hex="#000000",
        colour_name="Black",
    )
    archived_spool = inventory.create_spool(
        conn,
        14,
        colour_hex="#FFFFFF",
        colour_name="White",
    )
    inventory.archive_spool(conn, archived_spool["id"])

    return {
        "conn": conn,
        "serial_spool_id": serial_spool["id"],
        "unique_spool_id": unique_spool["id"],
        "petg_spool_id": petg_spool["id"],
        "archived_spool_id": archived_spool["id"],
    }


def test_not_present_returns_none(matcher):
    conn = matcher["conn"]
    reading = SlotReading(slot_no=1, present=False, serial="000100")
    assert match_slot(conn, reading) is None


def test_serial_match_uses_spool_id(matcher):
    conn = matcher["conn"]
    reading = SlotReading(slot_no=1, present=True, serial="000100")
    assert match_slot(conn, reading) == matcher["serial_spool_id"]


def test_short_serial_falls_back_to_preset_match(matcher):
    conn = matcher["conn"]
    reading = SlotReading(
        slot_no=1,
        present=True,
        serial="000001",
        colour_hex="#FFFFFF",
        material_code="101001",
        vendor_code="0276",
    )
    assert match_slot(conn, reading) == matcher["unique_spool_id"]


def test_fallback_unique_colour_and_material_code(matcher):
    conn = matcher["conn"]
    reading = SlotReading(
        slot_no=2,
        present=True,
        colour_hex="#FFFFFF",
        material_code="101001",
        vendor_code="0276",
    )
    assert match_slot(conn, reading) == matcher["unique_spool_id"]


def test_fallback_ambiguous_returns_none(matcher):
    conn = matcher["conn"]
    reading = SlotReading(
        slot_no=3,
        present=True,
        colour_hex="#FFFFFF",
        material_code="100001",
    )
    assert match_slot(conn, reading) is None


def test_archived_spool_is_never_matched(matcher):
    conn = matcher["conn"]
    reading = SlotReading(
        slot_no=4,
        present=True,
        colour_hex="#FFFFFF",
        material_code="100004",
    )
    assert match_slot(conn, reading) is None


def test_flat_material_name_matches_sunlu_petg_black(matcher):
    conn = matcher["conn"]
    reading = SlotReading(
        slot_no=1,
        present=True,
        material_name="PETG",
        colour_hex="#000000",
    )
    assert match_slot(conn, reading) == matcher["petg_spool_id"]
