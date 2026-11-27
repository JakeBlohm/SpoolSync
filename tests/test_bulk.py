"""Bulk move / archive / delete from the Spools page (multi-select)."""
from __future__ import annotations

import pytest

from spoolsync import inventory
from spoolsync import storage


def _slot_of(conn, spool_id):
    row = conn.execute("SELECT id FROM storage_slots WHERE spool_id = ?", (spool_id,)).fetchone()
    return row["id"] if row else None


def _slots(group):
    return [s["id"] for s in group["slots"]]


def _group(conn, name):
    return next(g for g in storage.list_storage(conn)["groups"] if g["name"] == name)


def test_bulk_fills_empty_slots_from_the_chosen_one(conn):
    storage.create_group(conn, "S4", 4)
    s4 = _slots(_group(conn, "S4"))
    a, b, c, d = (inventory.create_spool(conn, 1)["id"] for _ in range(4))
    storage.move_spool(conn, d, s4[1])            # slot 2 already taken by another spool
    moved = storage.bulk_move(conn, [a, b], s4[2])  # start at slot 3
    assert moved == [a, b]
    assert _slot_of(conn, a) == s4[2] and _slot_of(conn, b) == s4[3]
    assert _slot_of(conn, d) == s4[1]             # nobody swapped out
    storage.bulk_move(conn, [c], s4[3])           # slot 4 full -> wraps round to slot 1
    assert _slot_of(conn, c) == s4[0]


def test_bulk_keeps_spools_already_in_the_group(conn):
    storage.create_group(conn, "S4", 2)
    s4 = _slots(_group(conn, "S4"))
    a, b = (inventory.create_spool(conn, 1)["id"] for _ in range(2))
    storage.move_spool(conn, a, s4[1])
    assert storage.bulk_move(conn, [a, b], s4[0]) == [b]
    assert _slot_of(conn, a) == s4[1] and _slot_of(conn, b) == s4[0]


def test_bulk_refuses_when_not_enough_room_and_moves_nothing(conn):
    storage.create_group(conn, "S4", 1)
    s4 = _slots(_group(conn, "S4"))
    a, b = (inventory.create_spool(conn, 1)["id"] for _ in range(2))
    with pytest.raises(ValueError, match="1 empty slot"):
        storage.bulk_move(conn, [a, b], s4[0])
    assert _slot_of(conn, a) is None and _slot_of(conn, b) is None


def test_bulk_standalone_slot_takes_one(conn):
    slot = storage.create_slot(conn, "TPU holder")
    a, b = (inventory.create_spool(conn, 1)["id"] for _ in range(2))
    with pytest.raises(ValueError, match="standalone"):
        storage.bulk_move(conn, [a, b], slot["id"])
    storage.bulk_move(conn, [a], slot["id"])
    assert _slot_of(conn, a) == slot["id"]


def test_bulk_to_shelf_and_unplaced(conn):
    shelf = storage.create_group(conn, "Shelf", slotless=True)
    ids = [inventory.create_spool(conn, 1)["id"] for _ in range(3)]
    storage.bulk_move(conn, ids, None, group_id=shelf["id"])
    assert all(_slot_of(conn, i) is not None for i in ids)
    storage.bulk_move(conn, ids, None)
    assert all(_slot_of(conn, i) is None for i in ids)


def test_bulk_api_archive_delete_and_move(client):
    ids = [client.post("/api/spools", json={"preset_id": 1}).json()["id"] for _ in range(3)]
    g = client.post("/api/storage/groups", json={"name": "Rack", "slots": 3}).json()
    rack = client.get("/api/storage").json()["groups"]
    first = next(x for x in rack if x["id"] == g["id"])["slots"][0]["id"]
    r = client.post("/api/spools/bulk", json={"ids": ids, "action": "move", "slot_id": first})
    assert r.status_code == 200 and r.json()["done"] == ids

    r = client.post("/api/spools/bulk", json={"ids": ids[:2], "action": "archive"})
    assert r.json() == {"done": ids[:2], "errors": {}}
    assert all(client.get(f"/api/spools/{i}").json()["archived"] for i in ids[:2])

    r = client.post("/api/spools/bulk", json={"ids": [ids[2], 9999], "action": "delete"})
    assert r.json()["done"] == [ids[2]] and "9999" in r.json()["errors"]
    assert client.get(f"/api/spools/{ids[2]}").status_code == 404

    assert client.post("/api/spools/bulk", json={"ids": [], "action": "delete"}).status_code == 400
    assert client.post("/api/spools/bulk", json={"ids": ids, "action": "explode"}).status_code == 400


def test_preset_overrides_list_and_reset(client):
    preset = client.get("/api/presets").json()[0]
    a = client.post("/api/spools", json={"preset_id": preset["id"]}).json()["id"]
    b = client.post("/api/spools", json={"preset_id": preset["id"]}).json()["id"]
    c = client.post("/api/spools", json={"preset_id": preset["id"]}).json()["id"]
    client.post(f"/api/spools/{a}/weigh", json={"gross_g": 900, "empty_spool_g": 180})
    client.post(f"/api/spools/{b}/weigh", json={"gross_g": 900, "empty_spool_g": 250})
    over = client.get(f"/api/presets/{preset['id']}/overrides").json()
    assert [o["id"] for o in over] == [a, b] and over[0]["empty_spool_g"] == 180

    r = client.post(f"/api/presets/{preset['id']}/reset-overrides", json={"ids": [a]})
    assert r.json() == {"reset": [a]}
    client.patch(f"/api/presets/{preset['id']}", json={"spool_weight_g": 222})
    assert client.get(f"/api/spools/{a}").json()["empty_spool_g"] == 222   # follows the preset again
    assert client.get(f"/api/spools/{b}").json()["empty_spool_g"] == 250   # kept its own
    assert client.get(f"/api/spools/{c}").json()["empty_spool_g"] == 222
    assert client.get("/api/presets/9999/overrides").status_code == 404


def test_colour_temps_apply_to_spools(client):
    preset = client.get("/api/presets").json()[0]
    pid = preset["id"]
    client.patch(f"/api/presets/{pid}", json={"nozzle_temp": 220, "bed_temp": 60})
    red = client.post("/api/spools", json={"preset_id": pid, "colour_hex": "#e53935", "colour_name": "Red "}).json()["id"]
    blue = client.post("/api/spools", json={"preset_id": pid, "colour_hex": "#1E88E5", "colour_name": "Blue"}).json()["id"]

    colours = client.get(f"/api/presets/{pid}/colour-temps").json()
    assert {(c["colour_hex"], c["colour_name"]) for c in colours} >= {("#E53935", "Red"), ("#1E88E5", "Blue")}

    r = client.put(f"/api/presets/{pid}/colour-temps",
                   json=[{"colour_hex": "#E53935", "colour_name": "red", "nozzle_temp": 235},
                         {"colour_hex": "#1E88E5", "colour_name": "Blue"}])   # no temps -> not stored
    assert r.status_code == 200
    red_s = client.get(f"/api/spools/{red}").json()
    blue_s = client.get(f"/api/spools/{blue}").json()
    assert (red_s["nozzle_temp"], red_s["bed_temp"], red_s["colour_settings"]) == (235, 60, True)
    assert (blue_s["nozzle_temp"], blue_s["colour_settings"]) == (220, False)

    # the preset changing still reaches colours without their own nozzle temp
    client.patch(f"/api/presets/{pid}", json={"nozzle_temp": 225, "bed_temp": 65})
    assert client.get(f"/api/spools/{blue}").json()["nozzle_temp"] == 225
    assert client.get(f"/api/spools/{red}").json()["nozzle_temp"] == 235
    assert client.get(f"/api/spools/{red}").json()["bed_temp"] == 65

    from spoolsync.creality_link import material_payload
    assert material_payload(red_s, preset)["minTemp"] == 215

    assert client.put(f"/api/presets/{pid}/colour-temps", json=[{"colour_hex": "red"}]).status_code == 400
    assert client.put("/api/presets/9999/colour-temps", json=[]).status_code == 404


def test_orca_profile_uses_colour_temps(conn):
    from spoolsync import inventory, orca
    pid = inventory.list_presets(conn)[0]["id"]
    inventory.create_spool(conn, pid, colour_hex="#E53935", colour_name="Red")
    inventory.set_colour_temps(conn, pid, [{"colour_hex": "#E53935", "colour_name": "Red", "nozzle_temp": 241, "bed_temp": 71}])
    built = orca.build(conn)
    red = [p for p in built["profiles"] if "Red" in p["name"]]
    assert red and red[0]["json"]["nozzle_temperature"] == ["241"]
    assert red[0]["json"]["hot_plate_temp"] == ["71"]


def test_colour_orca_settings_merge_over_the_preset(conn):
    from spoolsync import inventory, orca
    pid = inventory.list_presets(conn)[0]["id"]
    inventory.update_preset(conn, pid, {"orca": {"flow_ratio": 0.95, "cost_per_kg": 20, "pressure_advance": 0.04}})
    inventory.create_spool(conn, pid, colour_hex="#E53935", colour_name="Red")
    inventory.create_spool(conn, pid, colour_hex="#1E88E5", colour_name="Blue")
    inventory.set_colour_temps(conn, pid, [
        {"colour_hex": "#E53935", "colour_name": "Red", "orca": {"cost_per_kg": 32.5, "flow_ratio": 0.98, "inherits": "x"}},
        {"colour_hex": "#1E88E5", "colour_name": "Blue", "orca": {}},  # nothing -> not stored
    ])
    listed = {c["colour_name"]: c for c in inventory.colour_temps(conn, pid)}
    assert listed["Red"]["orca"] == {"cost_per_kg": 32.5, "flow_ratio": 0.98}   # no per-colour base profile
    assert listed["Blue"]["orca"] == {}
    spools = {s["colour_name"]: s for s in inventory.list_spools(conn)}
    assert spools["Red"]["colour_settings"] and not spools["Blue"]["colour_settings"]
    profs = {p["name"]: p["json"] for p in orca.build(conn)["profiles"]}
    red = next(v for k, v in profs.items() if "Red" in k)
    blue = next(v for k, v in profs.items() if "Blue" in k)
    assert red["filament_cost"] == ["32.5"] and red["filament_flow_ratio"] == ["0.98"]
    assert red["pressure_advance"] == ["0.04"]                                    # still the preset's
    assert blue["filament_cost"] == ["20"] and blue["filament_flow_ratio"] == ["0.95"]
    with pytest.raises(ValueError):
        inventory.set_colour_temps(conn, pid, [{"colour_hex": "#E53935", "orca": {"flow_ratio": "lots"}}])


def test_new_orca_settings_and_notes_reach_the_profile(conn):
    from spoolsync import inventory, orca
    pid = inventory.list_presets(conn)[0]["id"]
    inventory.update_preset(conn, pid, {"orca": {"fan_off_first_layers": 2, "overhang_fan": 90, "z_hop": 0.2,
                                                "notes": "Glue stick on smooth PEI"}})
    assert inventory.get_preset(conn, pid)["orca"]["notes"] == "Glue stick on smooth PEI"
    inventory.create_spool(conn, pid, colour_hex="#E53935", colour_name="Red")
    inventory.set_colour_temps(conn, pid, [{"colour_hex": "#E53935", "colour_name": "Red",
                                            "orca": {"overhang_fan": 70, "notes": "ignored per colour"}}])
    prof = next(p["json"] for p in orca.build(conn)["profiles"] if "Red" in p["name"])
    assert prof["close_fan_the_first_x_layers"] == ["2"]
    assert prof["overhang_fan_speed"] == ["70"]          # the colour's own
    assert prof["filament_z_hop"] == ["0.2"]
    assert prof["filament_notes"][0].startswith("Glue stick on smooth PEI\n\nMade by SpoolSync")
    assert "notes" not in inventory.colour_temps(conn, pid)[0]["orca"]
