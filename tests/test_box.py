from __future__ import annotations

import json
import pathlib

import pytest

from spoolsync.box import SlotReading, slot_label, parse_box


def _load(name):
    return json.loads((pathlib.Path(__file__).parent / "fixtures" / name).read_text())


def test_parse_box_none():
    result = parse_box(None)
    assert result["slots"] == []
    assert result["loaded_slot"] is None


def test_parse_box_stock():
    box = _load("box_stock.json")["result"]["status"]["box"]
    result = parse_box(box)
    slots = result["slots"]

    assert len(slots) == 4
    assert [s.slot_no for s in slots] == [1, 2, 3, 4]
    assert result["loaded_slot"] is None

    slot1 = slots[0]
    assert slot1.present is True
    assert slot1.serial == "000001"
    assert slot1.vendor_code == "0276"
    assert slot1.colour_hex == "#FFFFFF"
    assert slot1.material_code == "101001"
    assert slot1.remaining_m == 35.0

    slot2 = slots[1]
    assert slot2.present is True
    assert slot2.raw_tag == ""

    slot3 = slots[2]
    assert slot3.present is False


def test_parse_box_flat():
    box = _load("box_flat.json")["result"]["status"]["box"]
    result = parse_box(box)
    slots = result["slots"]

    assert len(slots) == 5
    assert [s.slot_no for s in slots] == [1, 2, 3, 4, 0]
    assert result["loaded_slot"] == 2

    slot1 = slots[0]
    assert slot1.colour_hex == "#000000"
    assert slot1.material_name == "PETG"

    slot3 = slots[2]
    assert slot3.present is False


def test_slot_label():
    assert slot_label(0) == "Side"
    assert slot_label(1) == "1A"
    assert slot_label(4) == "1D"
    assert slot_label(6) == "2B"


def test_tag_key_with_raw_tag():
    reading = SlotReading(
        slot_no=1,
        present=True,
        raw_tag="BB5250276A21010010FFFFFF0165000001000000",
    )
    assert reading.tag_key() == "BB5250276A21010010FFFFFF0165000001000000"


def test_tag_key_without_raw_tag():
    reading = SlotReading(
        slot_no=2,
        present=True,
        material_code="101001",
        material_name="PLA",
        colour_hex="#FFFFFF",
    )
    assert reading.tag_key() == "101001|PLA|#FFFFFF|1"


def test_tag_key_not_present():
    reading = SlotReading(
        slot_no=3,
        present=False,
        material_code="100001",
        colour_hex="#000000",
    )
    assert reading.tag_key() == "100001||#000000|0"


def test_parse_box_real_no_cfs():
    fixture = pathlib.Path(__file__).parent / "fixtures" / "real" / "k2_box_no_cfs.json"
    with open(fixture, encoding="utf-8") as f:
        data = json.load(f)

    box = data["result"]["status"]["box"]
    result = parse_box(box)

    assert len(result["slots"]) == 0
    assert result["meta"]["state"] == "disconnect"
    assert result["meta"]["map"]["T1A"] == "T1A"
