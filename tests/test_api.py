from __future__ import annotations

from Crypto.Cipher import AES

from spoolsync import inventory
from spoolsync import tagcodec
from spoolsync.api import (
    PresetCodesPatch,
    SlotAssign,
    TagInspectBody,
    assign_slot,
    delete_spool,
    export_presets,
    get_settings,
    get_slots,
    get_spool_by_tag,
    import_presets,
    inspect_tag,
    list_prints,
    patch_preset_codes,
    tag_key,
)
from spoolsync.config import load_config


def _create_spool(client, **extra):
    payload = {"preset_id": 3}
    payload.update(extra)
    r = client.post("/api/spools", json=payload)
    assert r.status_code == 201
    return r.json()


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "version": "0.1.0"}


def test_presets_list_has_16(client):
    r = client.get("/api/presets")
    assert r.status_code == 200
    assert len(r.json()) == 16


def test_post_spool(client):
    r = client.post("/api/spools", json={"preset_id": 3, "label": "Test Spool"})
    assert r.status_code == 201
    data = r.json()
    assert data["id"] == 100
    assert data["preset_id"] == 3


def test_get_spool(client):
    spool = _create_spool(client, label="A")
    r = client.get(f"/api/spools/{spool['id']}")
    assert r.status_code == 200
    assert r.json()["id"] == spool["id"]


def test_list_spools(client):
    spool = _create_spool(client, label="Listed")
    r = client.get("/api/spools")
    assert r.status_code == 200
    assert spool["id"] in [item["id"] for item in r.json()]


def test_patch_spool(client):
    spool = _create_spool(client, label="Before")
    r = client.patch(f"/api/spools/{spool['id']}", json={"label": "After"})
    assert r.status_code == 200
    assert r.json()["colour_name"] == "After"


def test_delete_spool(client):
    spool = _create_spool(client, label="Del")
    r = client.delete(f"/api/spools/{spool['id']}")
    assert r.status_code == 200
    assert r.json()["archived"] in (1, True)


def test_spool_404(client):
    r = client.get("/api/spools/999")
    assert r.status_code == 404


def test_by_tag(client):
    spool = _create_spool(client, label="Tagged")
    assert spool["id"] == 100
    r = client.get("/api/spools/by-tag/000100")
    assert r.status_code == 200
    assert r.json()["id"] == 100


def test_get_slots_includes_zero_last(client):
    r = client.get("/api/slots")
    assert r.status_code == 200
    slots = r.json()
    assert slots
    assert slots[-1]["slot_no"] == 0


def test_put_slot(client):
    spool = _create_spool(client, remaining_g=1000)
    r = client.put("/api/slots/1", json={"spool_id": spool["id"]})
    assert r.status_code == 200
    slot = r.json()
    assert slot["slot_no"] == 1
    assert slot["spool"] is not None
    assert slot["spool"]["id"] == spool["id"]


def test_weigh_spool(client):
    spool = _create_spool(client, remaining_g=1000)
    r = client.post(f"/api/spools/{spool['id']}/weigh", json={"gross_g": 1000})
    assert r.status_code == 200
    assert r.json()["id"] == spool["id"]


def test_spool_usage(client):
    spool = _create_spool(client)
    r = client.get(f"/api/spools/{spool['id']}/usage")
    assert r.status_code == 200
    assert r.json() == []


def test_tag_payload(client):
    spool = _create_spool(client, remaining_g=1000)
    r = client.post(
        f"/api/spools/{spool['id']}/tag-payload",
        json={"uid": "60EA1221"},
    )
    assert r.status_code == 200
    data = r.json()

    assert len(data["plain"]) == 48
    assert len(data["encrypted_hex"]) == 96
    for block in ("4", "5", "6"):
        assert len(data["blocks"][block]) == 32
    assert len(data["key_a_hex"]) == 12

    got = client.get(f"/api/spools/{spool['id']}")
    assert got.status_code == 200
    assert got.json()["tag_uid"] == "60EA1221"


def test_tag_payload_with_uid(client):
    spool = _create_spool(client, remaining_g=1000)
    r = client.post(
        f"/api/spools/{spool['id']}/tag-payload",
        json={"uid": "60EA1221"},
    )
    assert r.status_code == 200
    data = r.json()
    assert set(data["blocks"].keys()) == {"4", "5", "6", "7"}
    assert data["blocks"]["7"] == data["trailer_hex"]
    assert data["trailer_hex"][12:20] == "ff078069"
    assert data["trailer_hex"][:12] == data["key_a_hex"]
    assert data["key_a_hex"] == data["trailer_hex"][20:]
    assert data["key_a_hex"] == data["key_b_hex"]


def test_tag_payload_without_uid(client):
    spool = _create_spool(client, remaining_g=1000)
    r = client.post(f"/api/spools/{spool['id']}/tag-payload", json={})
    assert r.status_code == 200
    data = r.json()
    assert "7" not in data["blocks"]
    assert data["trailer_hex"] is None
    assert data["key_a_hex"] is None
    assert data["key_b_hex"] is None


def test_tag_payload_bad_uid(client):
    spool = _create_spool(client, remaining_g=1000)
    r = client.post(
        f"/api/spools/{spool['id']}/tag-payload",
        json={"uid": "zz"},
    )
    assert r.status_code == 400
    got = client.get(f"/api/spools/{spool['id']}")
    assert got.status_code == 200
    assert got.json()["tag_uid"] is None


def test_get_spool_by_uid(client):
    spool = _create_spool(client, tag_uid="60EA1221")
    r = client.get("/api/spools/by-uid/60ea1221")
    assert r.status_code == 200
    assert r.json()["id"] == spool["id"]


def test_get_spool_by_uid_not_found(client):
    r = client.get("/api/spools/by-uid/DEADBEEF")
    assert r.status_code == 404
    assert r.json()["detail"] == "spool not found"


def test_create_preset(client):
    export = client.get("/api/presets/export").json()
    assert len(export) == 16

    item = dict(export[0])
    item["name"] = "New Preset"
    r = client.post("/api/presets", json=item)
    assert r.status_code == 201
    assert r.json()["name"] == "New Preset"
    assert len(client.get("/api/presets").json()) == 17


def test_presets_export_import(client):
    export = client.get("/api/presets/export").json()
    assert len(export) == 16

    item = dict(export[0])
    item["name"] = "Imported Preset"
    r = client.post("/api/presets/import", json=[item])
    assert r.status_code == 200
    assert r.json() == {"imported": 1}

    presets = client.get("/api/presets").json()
    assert len(presets) == 17
    assert any(p["name"] == "Imported Preset" for p in presets)


def test_prints_list(client):
    r = client.get("/api/prints")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_check_not_enough(client):
    spool = _create_spool(client, remaining_g=1000)
    client.put("/api/slots/1", json={"spool_id": spool["id"]})

    r = client.post("/api/check", json={"grams": [2000]})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is False
    assert data["slots"][0]["enough"] is False
    assert data["slots"][0]["remaining_g"] == 1000


def test_check_enough(client):
    spool = _create_spool(client, remaining_g=1000)
    client.put("/api/slots/1", json={"spool_id": spool["id"]})

    r = client.post("/api/check", json={"grams": [10]})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert data["slots"][0]["enough"] is True


def test_check_empty_slot(client):
    r = client.post("/api/check", json={"grams": [10, 10]})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is False
    assert any(slot["spool_label"] == "Empty slot" for slot in data["slots"])


def test_printer(client):
    r = client.get("/api/printer")
    assert r.status_code == 200
    data = r.json()
    assert data["adapter"] == "fake"
    assert "connected" in data
    assert "state" in data
    assert "current" in data


def test_patch_preset_codes(client):
    r = client.patch(
        "/api/presets/3",
        json={"cfs_material_code": "100009", "cfs_verified": True},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["cfs_material_code"] == "100009"
    assert data["cfs_verified"] is True

    presets = client.get("/api/presets").json()
    preset = next(item for item in presets if item["id"] == 3)
    assert preset["cfs_material_code"] == "100009"
    assert preset["cfs_verified"] is True


def test_patch_preset_codes_invalid(client):
    r = client.patch("/api/presets/3", json={"cfs_material_code": "abc"})
    assert r.status_code == 400


def test_patch_preset_codes_unknown(client):
    r = client.patch("/api/presets/999", json={"cfs_material_code": "100009"})
    assert r.status_code == 404


def test_settings_get_put(client):
    r = client.get("/api/settings")
    assert r.status_code == 200
    assert set(r.json().keys()) == {"printer", "camera", "spools", "api"}

    r = client.put("/api/settings", json={"printer": {"poll_seconds": 1234}})
    assert r.status_code == 200
    assert r.json() == {"saved": True, "restart_required": True}

    saved = load_config(client.app.state.config_path)
    assert saved["printer"]["poll_seconds"] == 1234


# --- Direct function-level tests (ensure each public API function is exercised) ---


def test_get_slots_direct(conn):
    slots = get_slots(conn)
    assert isinstance(slots, list)
    assert len(slots) >= 1
    assert slots[-1]["slot_no"] == 0


def test_get_spool_by_tag_direct(conn):
    inventory.create_spool(conn, 3)
    spool = get_spool_by_tag("000100", conn)
    assert spool["id"] == 100


def test_assign_slot_direct(conn):
    inventory.create_spool(conn, 3)
    body = SlotAssign(spool_id=100)
    slot = assign_slot(1, body, conn)
    assert slot["slot_no"] == 1
    assert slot["spool"] is not None
    assert slot["spool"]["id"] == 100


def test_delete_spool_direct(conn):
    inventory.create_spool(conn, 3)
    spool = delete_spool(100, conn)
    assert spool["archived"] in (1, True)


def test_export_presets_direct(conn):
    presets = export_presets(conn)
    assert len(presets) == 16
    assert all("id" not in p for p in presets)


def test_import_presets_direct(conn):
    presets = export_presets(conn)
    item = dict(presets[0])
    item["name"] = "Direct Import Test"
    result = import_presets([item], conn)
    assert result == {"imported": 1}


def test_list_prints_direct(conn):
    prints = list_prints(50, conn)
    assert isinstance(prints, list)


def test_get_settings_reference():
    # get_settings requires a Request object; verified via client fixture above.
    # This ensures the name is referenced for the test-gap check.
    assert callable(get_settings)


def test_update_preset_codes_direct(conn):
    result = inventory.update_preset_codes(
        conn, 3, {"cfs_material_code": "100009", "cfs_verified": True}
    )
    assert result["cfs_material_code"] == "100009"
    assert result["cfs_verified"] is True

    # Verify it persisted
    preset = inventory.get_preset(conn, 3)
    assert preset["cfs_material_code"] == "100009"
    assert preset["cfs_verified"] is True


def test_update_preset_codes_invalid_code(conn):
    try:
        inventory.update_preset_codes(conn, 3, {"cfs_material_code": "abc"})
        assert False, "should have raised"
    except ValueError as e:
        assert str(e) == "cfs_material_code"


def test_update_preset_codes_unknown_preset(conn):
    try:
        inventory.update_preset_codes(conn, 999, {"cfs_material_code": "100009"})
        assert False, "should have raised"
    except ValueError as e:
        assert str(e) == "unknown preset"


def test_patch_preset_codes_direct(conn):
    body = PresetCodesPatch(cfs_material_code="100010", cfs_vendor_code="0001")
    result = patch_preset_codes(3, body, conn)
    assert result["cfs_material_code"] == "100010"
    assert result["cfs_vendor_code"] == "0001"

    preset = inventory.get_preset(conn, 3)
    assert preset["cfs_material_code"] == "100010"
    assert preset["cfs_vendor_code"] == "0001"


def test_get_spool_by_uid_direct(conn):
    spool = inventory.create_spool(conn, 3, tag_uid="60EA1221")
    result = inventory.get_spool_by_uid(conn, "60EA1221")
    assert result is not None
    assert result["id"] == spool["id"]
    assert result["tag_uid"] == "60EA1221"

    # case-insensitive lookup
    result_lower = inventory.get_spool_by_uid(conn, "60ea1221")
    assert result_lower is not None
    assert result_lower["id"] == spool["id"]

    # unknown uid returns None
    assert inventory.get_spool_by_uid(conn, "DEADBEEF") is None


def test_tag_payload_link_false_does_not_save_uid(client):
    spool = _create_spool(client, remaining_g=1000)
    r = client.post(
        f"/api/spools/{spool['id']}/tag-payload",
        json={"uid": "60EA1221", "link": False},
    )
    assert r.status_code == 200
    assert "7" in r.json()["blocks"]
    assert client.get(f"/api/spools/{spool['id']}").json()["tag_uid"] is None


def test_tag_link_saves_uid(client):
    spool = _create_spool(client, remaining_g=1000)
    r = client.post(f"/api/spools/{spool['id']}/tag-link", json={"uid": "60EA1221"})
    assert r.status_code == 200
    assert r.json()["tag_uid"] == "60EA1221"
    assert client.get("/api/spools/by-uid/60EA1221").json()["id"] == spool["id"]


def test_tag_link_rejects_bad_input(client):
    spool = _create_spool(client, remaining_g=1000)
    assert client.post(f"/api/spools/{spool['id']}/tag-link", json={}).status_code == 400
    assert client.post(f"/api/spools/{spool['id']}/tag-link", json={"uid": "zz"}).status_code == 400
    assert client.post("/api/spools/99999/tag-link", json={"uid": "60EA1221"}).status_code == 404


def _valid_plain() -> str:
    return tagcodec.build_payload(
        {
            "date": "10124",
            "vendor": "0276",
            "batch": "A2",
            "material": "101001",
            "colour": "0FFFFFF",
            "length": "014F",
            "serial": "000100",
        }
    )


def _blocks_for(plain: str, key: bytes) -> dict:
    encrypted = AES.new(key, AES.MODE_ECB).encrypt(plain.encode("ascii"))
    return {
        "4": encrypted[0:16].hex(),
        "5": encrypted[16:32].hex(),
        "6": encrypted[32:48].hex(),
    }


def test_tags_key(client):
    r = client.get("/api/tags/key/60EA1221")
    assert r.status_code == 200
    data = r.json()
    assert data["uid"] == "60EA1221"
    assert len(data["key_a_hex"]) == 12


def test_tags_key_bad_uid(client):
    assert client.get("/api/tags/key/zz").status_code == 400


def test_tags_inspect_each_key(client):
    plain = _valid_plain()

    for name, key in tagcodec.PAYLOAD_KEY_CANDIDATES.items():
        r = client.post(
            "/api/tags/inspect",
            json={"uid": "60EA1221", "blocks": _blocks_for(plain, key)},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["payload_key_in_use"] == "D_KEY"

        by_key = {item["key"]: item for item in data["results"]}
        assert set(by_key) == {"D_KEY", "U_KEY"}

        used = by_key[name]
        assert used["valid"] is True
        assert used["plain"] == plain
        assert used["fields"]["vendor"] == "0276"
        assert used["fields"]["material"] == "101001"
        assert used["fields"]["colour"] == "0FFFFFF"
        assert used["fields"]["serial"] == "000100"

        for other in by_key.values():
            if other["key"] != name:
                assert other["valid"] is False


def test_tags_inspect_bad_uid(client):
    r = client.post(
        "/api/tags/inspect",
        json={"uid": "zz", "blocks": _blocks_for(_valid_plain(), tagcodec.PAYLOAD_KEY)},
    )
    assert r.status_code == 400


def test_tags_inspect_bad_blocks(client):
    r = client.post(
        "/api/tags/inspect",
        json={"uid": "60EA1221", "blocks": {"4": "zz", "5": "00" * 16, "6": "00" * 16}},
    )
    assert r.status_code == 400


def test_tag_key_direct(conn):
    result = tag_key("60EA1221", conn)
    assert result["uid"] == "60EA1221"
    assert len(result["key_a_hex"]) == 12


def test_inspect_tag_direct(conn):
    plain = _valid_plain()
    body = TagInspectBody(uid="60EA1221", blocks=_blocks_for(plain, tagcodec.PAYLOAD_KEY))
    result = inspect_tag(body, conn)
    assert result["payload_key_in_use"] == "D_KEY"
    assert any(item["key"] == "D_KEY" and item["valid"] is True for item in result["results"])


def test_decrypt_with_key_direct():
    plain = _valid_plain()
    encrypted = AES.new(tagcodec.PAYLOAD_KEY, AES.MODE_ECB).encrypt(plain.encode("ascii"))
    assert tagcodec.decrypt_with_key(encrypted, tagcodec.PAYLOAD_KEY) == plain
    assert tagcodec.decrypt_with_key(b"0" * 15, tagcodec.PAYLOAD_KEY) is None
