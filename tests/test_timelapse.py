import io
from datetime import datetime

from spoolsync import db, timelapse as tl

LISTING = """<html><body><table>
<tr><td><a href="../">../</a></td><td>-</td><td>-</td></tr>
<tr><td class="n"><a href="benchy_20261125.mp4">benchy_20261125.mp4</a></td><td class="m">2026-11-25 14:02:11</td><td class="s">11</td></tr>
<tr><td class="n"><a href="notes.txt">notes.txt</a></td><td class="m">2026-11-25 14:02:11</td><td class="s">3</td></tr>
</table></body></html>"""


class Resp(io.BytesIO):
    def __init__(self, body, ctype="text/html"):
        super().__init__(body)
        self.headers = {"Content-Type": ctype, "Content-Length": str(len(body))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def opener(files):
    def _open(url, timeout):
        if url.endswith("/video/"):
            return Resp(LISTING.encode())
        return Resp(files[url.rsplit("/", 1)[1]], "video/mp4")
    return _open


def make_conn(tmp_path):
    conn = db.connect(str(tmp_path / "s.db"))
    db.migrate(conn)
    return conn


def test_parse_listing_skips_parent():
    names = [e["name"] for e in tl.parse_listing(LISTING)]
    assert names == ["benchy_20261125.mp4", "notes.txt"]
    assert tl.parse_listing(LISTING)[0]["size"] == 11


def test_sync_copies_once_and_links_print(tmp_path):
    conn = make_conn(tmp_path)
    with conn:
        conn.execute("INSERT INTO prints (filename, started_at, ended_at, state) VALUES "
                     "('benchy.gcode', '2026-11-25T13:00:00', '2026-11-25T14:00:00', 'complete')")
    c = tl.TimelapseCopier("printer", tmp_path, opener=opener({"benchy_20261125.mp4": b"hello video"}))
    s = c.sync(conn)
    assert s["copied"] == 1 and s["failed"] == 0
    item = tl.list_local(conn)[0]
    assert item["print_file"] == "benchy.gcode"
    assert (tmp_path / "timelapses" / item["file"]).read_bytes() == b"hello video"
    assert c.sync(conn)["copied"] == 0  # second run: already copied


def test_short_download_is_rejected(tmp_path):
    conn = make_conn(tmp_path)
    c = tl.TimelapseCopier("printer", tmp_path, opener=opener({"benchy_20261125.mp4": b"cut"}))
    s = c.sync(conn)
    assert s["failed"] == 1 and s["copied"] == 0
    assert not list((tmp_path / "timelapses").iterdir())


def test_printer_offline(tmp_path):
    conn = make_conn(tmp_path)

    def boom(url, timeout):
        raise OSError("down")

    s = tl.TimelapseCopier("printer", tmp_path, opener=boom).sync(conn)
    assert s["copied"] == 0 and s["errors"]


def test_match_print_none_when_far(tmp_path):
    conn = make_conn(tmp_path)
    with conn:
        conn.execute("INSERT INTO prints (filename, started_at, ended_at, state) VALUES "
                     "('a.gcode', '2026-11-20T10:00:00', '2026-11-20T11:00:00', 'complete')")
    assert tl.match_print(conn, datetime(2026, 11, 25, 9, 0), "x.mp4") is None
