"""The real CFS boxsInfo (18 Dec 2026): one SpoolSync-written tag read by the CFS, two untagged
slots named by SpoolSync's CFS sync, one empty slot."""
import json
from pathlib import Path

from spoolsync.creality_link import cfs_materials, external_material, selected_slot

FIXTURE = Path(__file__).parent / "fixtures" / "real" / "k2_boxsinfo_cfs_tagged.json"


def _state():
    return {"boxsInfo": json.loads(FIXTURE.read_text(encoding="utf-8"))["boxsInfo"]}


def test_real_cfs_slots_parse():
    slots = cfs_materials(_state())
    assert sorted(slots) == [1, 2, 3, 4]
    tagged = slots[1]
    assert (tagged["rfid"], tagged["state"], tagged["colour_hex"].lower()) == ("00001", 2, "#fd404b")
    assert tagged["name"] == "Generic PLA"  # the K2 names a tagged slot after its material code
    assert (slots[2]["rfid"], slots[2]["state"], slots[2]["name"]) == ("0", 1, "White PETG Matte · Sunlu")
    assert slots[3]["state"] == 0 and slots[3]["type"] == ""
    assert selected_slot(_state()) is None


def test_real_external_holder_is_not_a_cfs_slot():
    ext = external_material(_state())
    assert ext is not None and ext["type"] == "PLA"
    assert all(m["box_id"] == 1 for m in cfs_materials(_state()).values())
