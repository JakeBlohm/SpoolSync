"""Print time, filament and thumbnail read out of a gcode (the K2's file list has none)."""
from __future__ import annotations

import base64

from spoolsync import gcode_meta
from spoolsync.files import LocalFiles
from spoolsync.library import ArchivingFiles

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 40

# INVENTED FIXTURE - replace with real data: an Orca K2 gcode's head and tail
HEAD = ("; HEADER_BLOCK_START\n; model printing time: 3h 2m 1s; total estimated time: 3h 10m 5s\n"
        "; total layer number: 120\n; HEADER_BLOCK_END\n\n; THUMBNAIL_BLOCK_START\n"
        "; thumbnail begin 300x300 64\n; " + base64.b64encode(PNG).decode() + "\n; thumbnail end\n"
        "; THUMBNAIL_BLOCK_END\nG28\n")
TAIL = ("; filament used [g] = 10.5, 0, 2.25\n; total filament weight [g] : 12.75\n"
        "; CONFIG_BLOCK_START\n; filament_colour = #FFFFFF;#000000;#FF0000\n"
        "; filament_type = PLA;PLA;PETG\n; layer_height = 0.2\n; CONFIG_BLOCK_END\n")


def test_parse():
    m = gcode_meta.parse(HEAD, TAIL)
    assert m["estimated_time"] == 3 * 3600 + 10 * 60 + 5
    assert m["filament_weight"] == 12.75 and m["layers"] == 120 and m["layer_height"] == 0.2
    assert m["used_colours"] == ["#FFFFFF", "#FF0000"] and m["used_types"] == ["PLA", "PETG"]
    assert gcode_meta.thumbnail(HEAD) == PNG
    assert gcode_meta.parse_duration("1d 2h") == 93600


def test_listing_is_filled_in_and_cached(tmp_path):
    lf = LocalFiles(tmp_path / "gcodes")
    (tmp_path / "gcodes" / "box.gcode").write_text(HEAD + "G1 X1\n" * 10 + TAIL)
    files = ArchivingFiles(lf, tmp_path / "lib")
    f = files.list("")["files"][0]
    assert f["estimated_time"] == 11405 and f["filament_weight"] == 12.75 and f["has_thumbnail"]
    assert files.thumbnail("box.gcode") == (PNG, "image/png")
    calls = []
    lf.read_ends = lambda *a: calls.append(a) or (b"", b"")
    assert files.list("")["files"][0]["estimated_time"] == 11405 and not calls  # cached


def test_thumbnail_prefers_our_copy_and_skips_junk_from_the_printer(tmp_path):
    """The K2 may list a thumbnail it can't serve as an image: use the one in the gcode."""
    lf = LocalFiles(tmp_path / "gcodes")
    (tmp_path / "gcodes" / "box.gcode").write_text(HEAD + "G1 X1\n" + TAIL)
    files = ArchivingFiles(lf, tmp_path / "lib")
    lf.thumbnail = lambda path: (b"<html>not found</html>", "image/png")
    # never listed yet: read from the gcode on demand, then kept
    assert files.thumbnail("box.gcode") == (PNG, "image/png")
    lf.read_ends = lambda *a: (_ for _ in ()).throw(AssertionError("read again"))
    assert files.thumbnail("box.gcode") == (PNG, "image/png")


def test_no_thumbnail_in_gcode_is_remembered(tmp_path):
    lf = LocalFiles(tmp_path / "gcodes")
    (tmp_path / "gcodes" / "plain.gcode").write_text("; nothing here\nG1 X1\n")
    files = ArchivingFiles(lf, tmp_path / "lib")
    assert not files.list("")["files"][0].get("has_thumbnail")
    calls = []
    real = lf.read_ends
    lf.read_ends = lambda *a: calls.append(a) or real(*a)
    assert files.thumbnail("plain.gcode") is None and not calls


def test_used_names_for_the_colour_dots():
    """Files tab: hovering a colour dot shows the sliced filament's quick name (Jake, 30 Nov)."""
    # INVENTED FIXTURE - replace with real data (Orca end-of-file lines)
    tail = ('; filament used [g] = 0.00, 12.50, 3.10\n; filament_type = PLA;PLA;PETG\n'
            '; filament_colour = #FFFFFF;#090909;#BAC4C4\n'
            '; filament_settings_id = "SS - White PLA · Sunlu";"SS - Black PLA Matte · ELEGOO";"SS - Grey PETG · Overture"\n')
    meta = gcode_meta.parse("", tail)
    assert meta["used_names"] == ["SS - Black PLA Matte · ELEGOO", "SS - Grey PETG · Overture"]
