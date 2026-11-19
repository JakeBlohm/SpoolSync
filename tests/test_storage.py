from __future__ import annotations

import pytest

from spoolsync import inventory
from spoolsync import storage
from spoolsync.box import slot_label


def _group_by_name(data: dict, name: str) -> dict:
    for group in data["groups"]:
        if group["name"] == name:
            return group
    raise AssertionError(f"group {name} not found")


def _slot_by_id(slots: list[dict], slot_id: int) -> dict:
    for slot in slots:
        if slot["id"] == slot_id:
            return slot
    raise AssertionError(f"slot {slot_id} not found")


def test_create_group_labels(conn):
    storage.create_group(conn, "S4", 4)

    data = storage.list_storage(conn)
    group = _group_by_name(data, "S4")

    assert [slot["label"] for slot in group["slots"]] == [
        "S4 · 1",
        "S4 · 2",
        "S4 · 3",
        "S4 · 4",
    ]


def test_standalone_slot(conn):
    slot = storage.create_slot(conn, "TPU holder")

    data = storage.list_storage(conn)
    found = _slot_by_id(data["standalone"], slot["id"])

    assert found["label"] == "TPU holder"
    assert found["group_id"] is None


def test_move_into_empty_slot(conn):
    group = storage.create_group(conn, "G", 2)
    spool = inventory.create_spool(conn, 3)
    slot_id = group["slots"][0]["id"]

    result = storage.move_spool(conn, spool["id"], slot_id)

    assert result["spool"]["id"] == spool["id"]

    place = storage.place_of(conn, spool["id"])
    assert place["kind"] == "storage"
    assert place["label"] == "G · 1"

    data = storage.list_storage(conn)
    slot = _slot_by_id(_group_by_name(data, "G")["slots"], slot_id)
    assert slot["spool"] is not None
    assert slot["spool"]["id"] == spool["id"]


def test_move_swap(conn):
    group = storage.create_group(conn, "Swap", 2)
    spool_a = inventory.create_spool(conn, 3)
    spool_b = inventory.create_spool(conn, 3)
    slot_1 = group["slots"][0]["id"]
    slot_2 = group["slots"][1]["id"]

    storage.move_spool(conn, spool_a["id"], slot_1)
    storage.move_spool(conn, spool_b["id"], slot_2)

    result = storage.move_spool(conn, spool_a["id"], slot_2)

    assert result["spool"]["id"] == spool_a["id"]
    assert result["swapped"] is not None
    assert result["swapped"]["id"] == spool_b["id"]

    data = storage.list_storage(conn)
    slots = _group_by_name(data, "Swap")["slots"]
    assert _slot_by_id(slots, slot_1)["spool"]["id"] == spool_b["id"]
    assert _slot_by_id(slots, slot_2)["spool"]["id"] == spool_a["id"]


def test_move_swap_to_unplaced(conn):
    group = storage.create_group(conn, "One", 1)
    spool_a = inventory.create_spool(conn, 3)
    spool_b = inventory.create_spool(conn, 3)
    slot_id = group["slots"][0]["id"]

    storage.move_spool(conn, spool_a["id"], slot_id)
    result = storage.move_spool(conn, spool_b["id"], slot_id)

    assert result["spool"]["id"] == spool_b["id"]

    data = storage.list_storage(conn)
    slot = _slot_by_id(_group_by_name(data, "One")["slots"], slot_id)
    assert slot["spool"] is not None
    assert slot["spool"]["id"] == spool_b["id"]

    place_a = storage.place_of(conn, spool_a["id"])
    assert place_a["kind"] == "none"


def test_delete_nonempty_group_raises(conn):
    group = storage.create_group(conn, "Full", 1)
    spool = inventory.create_spool(conn, 3)
    storage.move_spool(conn, spool["id"], group["slots"][0]["id"])

    with pytest.raises(ValueError, match="group not empty"):
        storage.delete_group(conn, group["id"])


def test_delete_nonempty_slot_raises(conn):
    slot = storage.create_slot(conn, "Holder")
    spool = inventory.create_spool(conn, 3)
    storage.move_spool(conn, spool["id"], slot["id"])

    with pytest.raises(ValueError, match="slot not empty"):
        storage.delete_slot(conn, slot["id"])


def test_effective_protection(conn):
    sealed_group = storage.create_group(conn, "SealedGroup", 1, protection="sealed")
    sealed_slot_id = sealed_group["slots"][0]["id"]

    data = storage.list_storage(conn)
    slot = _slot_by_id(_group_by_name(data, "SealedGroup")["slots"], sealed_slot_id)
    assert slot["protection"] == "sealed"

    storage.update_slot(conn, sealed_slot_id, protection="sealed")
    data = storage.list_storage(conn)
    slot = _slot_by_id(_group_by_name(data, "SealedGroup")["slots"], sealed_slot_id)
    assert slot["protection"] == "sealed"

    exposed_group = storage.create_group(conn, "ExposedGroup", 1, protection="exposed")
    exposed_slot_id = exposed_group["slots"][0]["id"]
    storage.update_slot(conn, exposed_slot_id, protection="sealed")

    data = storage.list_storage(conn)
    slot = _slot_by_id(_group_by_name(data, "ExposedGroup")["slots"], exposed_slot_id)
    assert slot["protection"] == "sealed"

    exposed_slot_group = storage.create_group(conn, "ExposedSlotGroup", 1, protection="exposed")
    exposed_slot = exposed_slot_group["slots"][0]["id"]
    storage.update_slot(conn, exposed_slot, protection="exposed")

    data = storage.list_storage(conn)
    slot = _slot_by_id(_group_by_name(data, "ExposedSlotGroup")["slots"], exposed_slot)
    assert slot["protection"] == "exposed"


def test_add_group_slot(conn):
    group = storage.create_group(conn, "Grow", 2)
    new_slot = storage.add_group_slot(conn, group["id"])

    assert new_slot["group_id"] == group["id"]
    assert new_slot["position"] == 3
    assert new_slot["label"] == "Grow · 3"

    data = storage.list_storage(conn)
    grown = _group_by_name(data, "Grow")
    assert len(grown["slots"]) == 3


def test_update_group(conn):
    group = storage.create_group(conn, "Rename", 1, protection="exposed")

    updated = storage.update_group(conn, group["id"], name="Renamed", protection="sealed")
    assert updated["name"] == "Renamed"
    assert updated["protection"] == "sealed"

    data = storage.list_storage(conn)
    found = _group_by_name(data, "Renamed")
    assert found["protection"] == "sealed"


def test_status_for():
    from spoolsync import moisture

    assert moisture.status_for(0.0) == "dry"


def test_load_remembers_home_slot(conn):
    group = storage.create_group(conn, "Home", 1)
    slot_id = group["slots"][0]["id"]
    spool = inventory.create_spool(conn, 3)
    storage.move_spool(conn, spool["id"], slot_id)

    storage.load_spool(conn, spool["id"])

    assert storage.place_of(conn, spool["id"])["kind"] == "printer"
    row = conn.execute(
        "SELECT home_slot_id FROM spools WHERE id = ?", (spool["id"],)
    ).fetchone()
    assert row["home_slot_id"] == slot_id

    slot_zero = conn.execute(
        "SELECT spool_id FROM slots WHERE printer_id = 1 AND slot_no = 0"
    ).fetchone()
    assert slot_zero["spool_id"] == spool["id"]


def test_load_second_spool_sends_first_home(conn):
    group = storage.create_group(conn, "Two", 2)
    slot_1 = group["slots"][0]["id"]
    slot_2 = group["slots"][1]["id"]
    spool_a = inventory.create_spool(conn, 3)
    spool_b = inventory.create_spool(conn, 3)

    storage.move_spool(conn, spool_a["id"], slot_1)
    storage.load_spool(conn, spool_a["id"])
    storage.move_spool(conn, spool_b["id"], slot_2)
    storage.load_spool(conn, spool_b["id"])

    place_a = storage.place_of(conn, spool_a["id"])
    assert place_a["kind"] == "storage"
    assert place_a["label"] == "Two · 1"

    place_b = storage.place_of(conn, spool_b["id"])
    assert place_b["kind"] == "printer"

    slot_zero = conn.execute(
        "SELECT spool_id FROM slots WHERE printer_id = 1 AND slot_no = 0"
    ).fetchone()
    assert slot_zero["spool_id"] == spool_b["id"]


def test_load_second_spool_unplaces_first_when_home_taken(conn):
    group = storage.create_group(conn, "One", 1)
    slot_id = group["slots"][0]["id"]
    spool_a = inventory.create_spool(conn, 3)
    spool_b = inventory.create_spool(conn, 3)

    storage.move_spool(conn, spool_a["id"], slot_id)
    storage.load_spool(conn, spool_a["id"])
    storage.move_spool(conn, spool_b["id"], slot_id)
    storage.load_spool(conn, spool_b["id"])

    assert storage.place_of(conn, spool_a["id"])["kind"] == "none"
    assert storage.place_of(conn, spool_b["id"])["kind"] == "printer"


def test_unload_returns_home(conn):
    group = storage.create_group(conn, "Return", 1)
    slot_id = group["slots"][0]["id"]
    spool = inventory.create_spool(conn, 3)

    storage.move_spool(conn, spool["id"], slot_id)
    storage.load_spool(conn, spool["id"])
    storage.unload_spool(conn, spool["id"])

    place = storage.place_of(conn, spool["id"])
    assert place["kind"] == "storage"
    assert place["label"] == "Return · 1"
    slot_zero = conn.execute(
        "SELECT spool_id FROM slots WHERE printer_id = 1 AND slot_no = 0"
    ).fetchone()
    assert slot_zero["spool_id"] is None


def test_unload_to_occupied_slot_raises(conn):
    group = storage.create_group(conn, "Occupied", 2)
    slot_1 = group["slots"][0]["id"]
    slot_2 = group["slots"][1]["id"]
    spool_a = inventory.create_spool(conn, 3)
    spool_b = inventory.create_spool(conn, 3)

    storage.move_spool(conn, spool_a["id"], slot_1)
    storage.load_spool(conn, spool_a["id"])
    storage.move_spool(conn, spool_b["id"], slot_2)

    with pytest.raises(ValueError, match="slot not empty"):
        storage.unload_spool(conn, spool_a["id"], slot_2)


def test_place_of_printer_and_cfs(conn):
    printer_spool = inventory.create_spool(conn, 3)
    with conn:
        if conn.execute("SELECT 1 FROM slots WHERE printer_id = 1 AND slot_no = 0").fetchone() is None:
            conn.execute(
                "INSERT INTO slots (printer_id, slot_no, spool_id) VALUES (1, 0, ?)",
                (printer_spool["id"],),
            )
        else:
            conn.execute(
                "UPDATE slots SET spool_id = ? WHERE printer_id = 1 AND slot_no = 0",
                (printer_spool["id"],),
            )

    place = storage.place_of(conn, printer_spool["id"])
    assert place["kind"] == "printer"
    assert place["label"] == "On printer"
    assert place["protection"] == "exposed"

    cfs_spool = inventory.create_spool(conn, 3)
    with conn:
        if conn.execute("SELECT 1 FROM slots WHERE printer_id = 1 AND slot_no = 1").fetchone() is None:
            conn.execute(
                "INSERT INTO slots (printer_id, slot_no, spool_id) VALUES (1, 1, ?)",
                (cfs_spool["id"],),
            )
        else:
            conn.execute(
                "UPDATE slots SET spool_id = ? WHERE printer_id = 1 AND slot_no = 1",
                (cfs_spool["id"],),
            )

    place = storage.place_of(conn, cfs_spool["id"])
    assert place["kind"] == "cfs"
    assert place["label"] == slot_label(1)
    assert place["protection"] == "sealed"
