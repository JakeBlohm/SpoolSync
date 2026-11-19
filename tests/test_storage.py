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


PLA, PETG, TPU = 1, 3, 5   # seeded preset ids (Sunlu PLA / PETG / TPU 95A)


def _setup_owner_layout(conn):
    """Jake's setup: S4 dryer (4 slots, prints from it, not TPU), a TPU holder above the
    printer (TPU only, and TPU must print from it) and an unsorted shelf."""
    s4 = storage.create_group(conn, "S4", 4, "drying", print_from=True, materials="PLA, PLA+, PETG, Silk PLA")
    holder = storage.create_slot(conn, "TPU holder", "exposed", print_from=True, materials="TPU",
                                 required_for="TPU")
    shelf = storage.create_group(conn, "Shelf", protection="container", slotless=True)
    return s4, holder, shelf


def _feeding(conn):
    row = conn.execute("SELECT spool_id FROM slots WHERE printer_id = 1 AND slot_no = 0").fetchone()
    return row["spool_id"] if row else None


def test_load_without_print_from_locations_feeds_in_place(conn):
    group = storage.create_group(conn, "Box", 1)
    spool = inventory.create_spool(conn, PLA)
    storage.move_spool(conn, spool["id"], group["slots"][0]["id"])

    result = storage.load_spool(conn, spool["id"])

    assert result["status"] == "loaded" and result["moved"] is False
    assert _feeding(conn) == spool["id"]
    place = storage.place_of(conn, spool["id"])
    assert place["kind"] == "storage" and place["feeding"] is True
    assert place["label"] == "Box · 1 · feeding"


def test_pla_in_s4_stays_and_feeds_keeping_drying_protection(conn):
    s4, _, _ = _setup_owner_layout(conn)
    spool = inventory.create_spool(conn, PLA)
    storage.move_spool(conn, spool["id"], s4["slots"][1]["id"])

    result = storage.load_spool(conn, spool["id"])

    assert result["status"] == "loaded" and result["moved"] is False
    place = storage.place_of(conn, spool["id"])
    assert place["slot_id"] == s4["slots"][1]["id"]
    assert place["protection"] == "drying"
    assert _feeding(conn) == spool["id"]


def test_only_one_spool_feeds(conn):
    s4, _, _ = _setup_owner_layout(conn)
    a = inventory.create_spool(conn, PLA)
    b = inventory.create_spool(conn, PETG)
    storage.move_spool(conn, a["id"], s4["slots"][0]["id"])
    storage.move_spool(conn, b["id"], s4["slots"][1]["id"])

    storage.load_spool(conn, a["id"])
    storage.load_spool(conn, b["id"])

    assert _feeding(conn) == b["id"]
    assert storage.place_of(conn, a["id"])["feeding"] is False
    assert storage.place_of(conn, a["id"])["slot_id"] == s4["slots"][0]["id"]  # never moved


def test_tpu_in_s4_moves_to_the_tpu_holder(conn):
    s4, holder, _ = _setup_owner_layout(conn)
    tpu = inventory.create_spool(conn, TPU)
    storage.move_spool(conn, tpu["id"], s4["slots"][2]["id"])

    result = storage.load_spool(conn, tpu["id"])

    assert result["status"] == "loaded" and result["moved"] is True
    assert storage.place_of(conn, tpu["id"])["slot_id"] == holder["id"]
    assert _feeding(conn) == tpu["id"]


def test_tpu_holder_taken_asks_where_the_old_spool_goes_then_swaps(conn):
    s4, holder, _ = _setup_owner_layout(conn)
    old = inventory.create_spool(conn, TPU)
    new = inventory.create_spool(conn, TPU)
    storage.move_spool(conn, old["id"], holder["id"])
    storage.move_spool(conn, new["id"], s4["slots"][3]["id"])

    ask = storage.load_spool(conn, new["id"])
    assert ask["status"] == "choose_displaced"
    assert ask["occupant"]["id"] == old["id"] and ask["can_swap"] is True

    done = storage.load_spool(conn, new["id"], holder["id"], {"mode": "swap"})
    assert done["status"] == "loaded" and done["displaced"]["id"] == old["id"]
    assert storage.place_of(conn, new["id"])["slot_id"] == holder["id"]
    assert storage.place_of(conn, old["id"])["slot_id"] == s4["slots"][3]["id"]


def test_displaced_spool_can_go_on_a_slotless_shelf(conn):
    s4, holder, shelf = _setup_owner_layout(conn)
    old = inventory.create_spool(conn, TPU)
    new = inventory.create_spool(conn, TPU)
    storage.move_spool(conn, old["id"], holder["id"])

    done = storage.load_spool(conn, new["id"], holder["id"], {"mode": "group", "id": shelf["id"]})

    assert done["status"] == "loaded"
    place = storage.place_of(conn, old["id"])
    assert place["kind"] == "storage" and place["label"] == "Shelf"
    assert place["protection"] == "container"


def test_petg_on_shelf_asks_which_s4_slot(conn):
    s4, _, shelf = _setup_owner_layout(conn)
    petg = inventory.create_spool(conn, PETG)
    storage.move_spool(conn, petg["id"], None, group_id=shelf["id"])

    ask = storage.load_spool(conn, petg["id"])
    assert ask["status"] == "choose_target"
    assert {o["id"] for o in ask["options"]} == {slot["id"] for slot in s4["slots"]}

    done = storage.load_spool(conn, petg["id"], s4["slots"][2]["id"])
    assert done["status"] == "loaded"
    assert storage.place_of(conn, petg["id"])["label"] == "S4 · 3 · feeding"
    # the shelf's hidden slot row is cleaned up
    assert storage.list_storage(conn)["groups"][1]["slots"] == []


def test_swap_needs_a_place_to_swap_into(conn):
    _, holder, _ = _setup_owner_layout(conn)
    old = inventory.create_spool(conn, TPU)
    new = inventory.create_spool(conn, TPU)   # unplaced
    storage.move_spool(conn, old["id"], holder["id"])
    ask = storage.load_spool(conn, new["id"])
    assert ask["status"] == "choose_displaced" and ask["can_swap"] is False
    with pytest.raises(ValueError, match="no place to swap"):
        storage.load_spool(conn, new["id"], holder["id"], {"mode": "swap"})


def test_material_with_no_allowed_location_is_refused(conn):
    _setup_owner_layout(conn)
    abs_spool = inventory.create_spool(conn, 14)   # Generic ABS: neither S4 nor holder allow it
    with pytest.raises(ValueError, match="no print-from location accepts ABS"):
        storage.load_spool(conn, abs_spool["id"])


def test_target_must_be_allowed(conn):
    s4, holder, _ = _setup_owner_layout(conn)
    pla = inventory.create_spool(conn, PLA)
    with pytest.raises(ValueError, match="can't feed PLA"):
        storage.load_spool(conn, pla["id"], holder["id"])


def test_unload_only_stops_feeding(conn):
    s4, _, _ = _setup_owner_layout(conn)
    spool = inventory.create_spool(conn, PLA)
    storage.move_spool(conn, spool["id"], s4["slots"][0]["id"])
    storage.load_spool(conn, spool["id"])

    storage.unload_spool(conn, spool["id"])

    assert _feeding(conn) is None
    assert storage.place_of(conn, spool["id"])["label"] == "S4 · 1"


def test_slotless_group_rules(conn):
    shelf = storage.create_group(conn, "Shelf", slotless=True, print_from=True)
    assert shelf["slots"] == [] and shelf["slotless"] is True and shelf["print_from"] is False
    with pytest.raises(ValueError, match="no slots"):
        storage.add_group_slot(conn, shelf["id"])
    a = inventory.create_spool(conn, PLA)
    b = inventory.create_spool(conn, PETG)
    storage.move_spool(conn, a["id"], None, group_id=shelf["id"])
    storage.move_spool(conn, b["id"], None, group_id=shelf["id"])
    assert len(storage.list_storage(conn)["groups"][0]["slots"]) == 2
    storage.move_spool(conn, a["id"], None)
    assert len(storage.list_storage(conn)["groups"][0]["slots"]) == 1


def test_parse_materials():
    assert storage.parse_materials(" tpu, Pla+ ,, silk  pla, TPU") == ["TPU", "PLA+", "SILK PLA"]
    assert storage.parse_materials(None) == []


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
