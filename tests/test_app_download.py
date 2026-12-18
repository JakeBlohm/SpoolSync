from pathlib import Path

from fastapi.testclient import TestClient

from spoolsync.app_download import AppDownload


class FakeGit:
    """Pretends to be git: the remote `app` branch holds `files` (None = no such branch)."""

    def __init__(self, files):
        self.files = files
        self.calls = []

    def __call__(self, args, timeout=120):
        self.calls.append(args)
        if args[:2] == ["git", "-C"] and "get-url" in args:
            return 0, b"git@github.com:JakeBlohm/SpoolSync.git\n"
        if args[:2] == ["git", "-C"] and "core.sshCommand" in args:
            return 1, b""
        if args[:3] == ["git", "init", "-q"]:
            Path(args[-1]).mkdir(parents=True, exist_ok=True)
            (Path(args[-1]) / "HEAD").write_text("ref: refs/heads/main\n")
            return 0, b""
        if "fetch" in args:
            if self.files is None:
                return 128, b"fatal: couldn't find remote ref refs/heads/app"
            return 0, b""
        if "show" in args:
            name = args[-1].split(":", 1)[1]
            if name in (self.files or {}):
                return 0, self.files[name]
            return 128, b"fatal: path does not exist"
        return 0, b""


def test_fetches_the_apk_and_version(tmp_path):
    git = FakeGit({"SpoolSync.apk": b"PK-apk-bytes", "version.txt": b"0.2.40 (commit abc1234)\n"})
    dl = AppDownload(tmp_path, root=tmp_path, run=git)
    info = dl.info()
    assert info["available"] is True
    assert info["version"] == "0.2.40 (commit abc1234)"
    assert info["size"] == len(b"PK-apk-bytes")
    assert (tmp_path / "SpoolSync.apk").read_bytes() == b"PK-apk-bytes"
    # the main clone is only asked for its URL, never fetched into
    assert not any(a[:2] == ["git", "-C"] and "fetch" in a for a in git.calls)


def test_fetches_at_most_every_ten_minutes(tmp_path):
    now = [1000.0]
    git = FakeGit({"SpoolSync.apk": b"x", "version.txt": b"v"})
    dl = AppDownload(tmp_path, root=tmp_path, run=git, clock=lambda: now[0])
    dl.refresh()
    dl.refresh()
    assert sum("fetch" in a for a in git.calls) == 1
    now[0] += 601
    dl.refresh()
    assert sum("fetch" in a for a in git.calls) == 2


def test_no_build_yet(tmp_path):
    dl = AppDownload(tmp_path, root=tmp_path, run=FakeGit(None))
    info = dl.info()
    assert info["available"] is False
    assert info["error"] == "no app build yet"


def test_routes_need_no_token(tmp_path, monkeypatch):
    from spoolsync import app as app_module

    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(f"demo: true\ndatabase:\n  path: {tmp_path / 'db.sqlite'}\napi:\n  token: secret\n")
    application = app_module.create_app(str(cfg_path))
    application.state.app_download = AppDownload(
        tmp_path, root=tmp_path, run=FakeGit({"SpoolSync.apk": b"PK", "version.txt": b"0.2.40"}))
    client = TestClient(application)
    assert client.get("/app/version").json()["version"] == "0.2.40"
    r = client.get("/app/SpoolSync.apk")
    assert r.status_code == 200
    assert r.content == b"PK"
    assert r.headers["content-type"] == "application/vnd.android.package-archive"
