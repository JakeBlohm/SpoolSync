from datetime import date
import os
import pytest

from spoolsync.tagcodec import (
    date_code,
    length_code,
    build_payload,
    split_fields,
    encrypt_payload,
    decrypt_payload,
    derive_key_a,
    sector_trailer,
    payload_for_spool,
    FIELDS,
)


def _valid_fields() -> dict:
    return {
        "date": "B1726",
        "vendor": "0276",
        "batch": "A2",
        "material": "101001",
        "colour": "0FFFFFF",
        "length": "014F",
        "serial": "000100",
        "reserved": "0" * 14,
    }


def test_date_code():
    assert date_code(date(2026, 11, 17)) == "B1726"


def test_length_code():
    assert length_code(1000, 1.24, 1.75) == "014F"


def test_build_payload_valid():
    payload = build_payload(_valid_fields())
    assert len(payload) == 48
    assert sum(length for _, length in FIELDS) == 48


def test_build_payload_wrong_vendor_length():
    fields = _valid_fields()
    fields["vendor"] = "027"
    with pytest.raises(ValueError) as excinfo:
        build_payload(fields)
    assert "vendor" in str(excinfo.value)


def test_encrypt_decrypt_roundtrip():
    p = build_payload(_valid_fields())
    c = encrypt_payload(p)
    assert len(c) == 48
    assert c != p.encode("ascii")
    assert decrypt_payload(c) == p


def test_split_fields_40char():
    fields = split_fields("BB5250276A21010010FFFFFF0165000001000000")
    assert fields["vendor"] == "0276"
    assert fields["material"] == "101001"
    assert fields["colour"] == "0FFFFFF"
    assert fields["length"] == "0165"
    assert fields["serial"] == "000001"


def test_derive_key_a_length():
    result = derive_key_a(bytes.fromhex("60EA1221"))
    assert len(result) == 6


@pytest.mark.xfail(strict=False, reason="vector from cfs-programmer docs, unverified")
def test_derive_key_a_vector():
    assert derive_key_a(bytes.fromhex("60EA1221")).hex().upper() == "1F1E83A97182"


def test_sector_trailer():
    uid = bytes.fromhex("60EA1221")
    t = sector_trailer(uid)
    assert len(t) == 16
    assert t[6:10].hex().upper() == "FF078069"
    assert t[0:6] == t[10:16] == derive_key_a(uid)


def test_payload_for_spool():
    spool = {"id": 100, "colour_hex": "#E53935", "remaining_g": 1000}
    preset = {
        "cfs_vendor_code": "0276",
        "cfs_material_code": "100003",
        "density": 1.24,
        "diameter": 1.75,
    }
    payload = payload_for_spool(spool, preset, date(2026, 11, 17))
    fields = split_fields(payload)
    assert fields["serial"] == "000100"
    assert fields["colour"] == "0E53935"
    assert fields["material"] == "100003"
    assert fields["vendor"] == "0276"
    assert fields["date"] == "B1726"
    assert fields["length"] == "014F"


def test_real_tag_bin():
    path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "fixtures",
        "real_tag.bin",
    )
    if not os.path.exists(path):
        pytest.skip("place a MIFARE 1K dump (1024 bytes) at tests/fixtures/real_tag.bin")

    with open(path, "rb") as f:
        data = f.read()

    block = data[64:112]
    plain = decrypt_payload(block)
    assert len(plain) == 48
    assert plain.isalnum()
    assert encrypt_payload(plain) == block
