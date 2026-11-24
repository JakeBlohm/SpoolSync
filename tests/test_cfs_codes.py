"""Automatic CFS material codes from Creality's real material list."""
from datetime import date

from spoolsync import cfs_codes, inventory, tagcodec
from spoolsync.box import SlotReading
from spoolsync.slot_matcher import match_slot


def test_auto_codes_by_material_and_finish():
    a = cfs_codes.auto
    assert a("PLA")["material_code"] == "100001"
    assert a("PLA", "silk")["material_code"] == "100002"
    assert a("Silk PLA")["material_code"] == "100002"
    assert a("PLA+")["material_code"] == "100001"
    assert a("PETG")["material_code"] == "100003"
    assert a("ABS")["material_code"] == "100004"
    assert a("TPU-95A")["material_code"] == "100005"   # the old seed said 100008 (that's PA)
    assert a("ASA")["material_code"] == "100007"       # the old seed said 100005 (that's TPU)
    assert a("PETG-CF")["material_code"] == "100014"
    assert a("PA6-CF")["material_code"] == "100016"
    assert a("Weird stuff")["material_code"] == "100001"
    assert all(a(m)["vendor_code"] == "0000" for m in ("PLA", "PETG"))


def test_creality_products_get_their_own_code():
    assert cfs_codes.auto("PLA", "", "Creality Hyper PLA", "Creality") == {
        "material_code": "101001", "vendor_code": "0276", "name": "Hyper PLA"}
    assert cfs_codes.auto("PETG", "", "Creality Hyper PETG", "Creality")["material_code"] == "106002"
    assert cfs_codes.auto("PLA", "", "Creality CR-PLA", "Creality")["material_code"] == "104001"
    # a Creality preset that isn't one of Creality's named products still gets the generic one
    assert cfs_codes.auto("PETG", "", "Creality Mystery PETG", "Creality")["material_code"] == "100003"


def test_own_code_wins():
    e = cfs_codes.effective({"material": "PLA", "cfs_material_code": "114001", "cfs_vendor_code": "0276"})
    assert e == {"material_code": "114001", "vendor_code": "0276", "name": "CR-PLA Matte", "auto": False}
    assert cfs_codes.effective({"material": "PETG", "cfs_material_code": ""})["auto"] is True


def test_seed_and_migration_leave_only_checked_codes(conn):
    presets = {p["name"]: p for p in inventory.list_presets(conn)}
    assert presets["Creality Hyper PLA"]["cfs_material_code"] == "101001"
    assert presets["Generic TPU"]["cfs_material_code"] == ""
    assert presets["Generic TPU"]["cfs"]["material_code"] == "100005"
    assert presets["Generic ASA"]["cfs"]["material_code"] == "100007"


def test_tag_uses_auto_code_and_matcher_finds_it(conn):
    preset = inventory.create_preset(conn, {"name": "Sunlu Matte Rapid PETG", "brand": "Sunlu", "material": "PETG"})
    spool = inventory.create_spool(conn, preset["id"], colour_hex="#151616")
    plain = tagcodec.payload_for_spool(spool, preset, date(2026, 11, 24))
    fields = tagcodec.parse_payload(plain) if hasattr(tagcodec, "parse_payload") else None
    assert "100003" in plain and "0000" in plain and "0151616" in plain
    if fields:
        assert fields["material"] == "100003"
    reading = SlotReading(slot_no=1, present=True, serial="000000", material_code="100003", vendor_code="0000",
                          colour_hex="#151616", material_name="")
    assert match_slot(conn, reading) == spool["id"]


def test_blank_code_can_be_set_back_to_auto(client):
    p = client.post("/api/presets", json={"name": "X PETG", "brand": "X", "material": "PETG",
                                          "cfs_material_code": "106002", "cfs_vendor_code": "0276"}).json()
    assert p["cfs"]["auto"] is False and p["cfs"]["name"] == "Hyper PETG"
    out = client.patch(f"/api/presets/{p['id']}", json={"cfs_material_code": "", "cfs_vendor_code": ""}).json()
    assert out["cfs"] == {"material_code": "100003", "vendor_code": "0000", "name": "Generic PETG", "auto": True}
    assert client.patch(f"/api/presets/{p['id']}", json={"cfs_material_code": "12"}).status_code == 400


def test_serial_identifies_exact_spool_but_colour_must_agree(conn):
    preset = inventory.create_preset(conn, {"name": "Sunlu Matte Rapid PETG", "brand": "Sunlu", "material": "PETG"})
    a = inventory.create_spool(conn, preset["id"], colour_hex="#151616")
    b = inventory.create_spool(conn, preset["id"], colour_hex="#151616")
    tag = lambda serial, colour: SlotReading(slot_no=1, present=True, serial=f"{serial:06d}",
                                             material_code="100003", vendor_code="0000", colour_hex=colour)
    assert match_slot(conn, tag(b["id"], "#151616")) == b["id"]      # exact roll out of two identical
    assert match_slot(conn, tag(a["id"], "#151616")) == a["id"]
    assert match_slot(conn, tag(a["id"], "#FF0000")) is None          # serial clash from a foreign tag
    assert match_slot(conn, tag(5, "#151616")) is None                # two identical, no serial: ask
