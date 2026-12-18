"""Serve the phone app (SpoolSync.apk) from SpoolSync itself.

GitHub Actions builds the app and force-pushes it to the repo's `app` branch as a single commit
(SpoolSync.apk + version.txt). The server already reads the repo with its deploy key, so it fetches
that branch into its own small bare repo in the data folder, copies the file out and prunes the
old builds. The main clone is never touched, so the updater's history stays clean.
"""
from __future__ import annotations

import os
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRANCH = "app"
APK = "SpoolSync.apk"
MAX_AGE = 600  # seconds between fetches


class AppDownload:
    def __init__(self, cache_dir: Path, root: Path = ROOT, run=None, clock=time.time):
        self.cache_dir = Path(cache_dir)
        self.root = Path(root)
        self._run = run or self._default_run
        self._clock = clock
        self._lock = threading.Lock()
        self._fetched_at: float | None = None
        self.last_error = ""

    @staticmethod
    def _default_run(args: list[str], timeout: int = 120) -> tuple[int, bytes]:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        try:
            p = subprocess.run(args, capture_output=True, timeout=timeout, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 1, str(exc).encode()
        return p.returncode, p.stdout + p.stderr if p.returncode else p.stdout

    @property
    def repo(self) -> Path:
        return self.cache_dir / "app-build.git"

    @property
    def apk_path(self) -> Path:
        return self.cache_dir / APK

    @property
    def version_path(self) -> Path:
        return self.cache_dir / "app-version.txt"

    def _git(self, *args: str) -> tuple[int, bytes]:
        return self._run(["git", "--git-dir", str(self.repo), *args])

    def _origin(self) -> tuple[str, str]:
        """The main clone's origin URL and ssh command (the deploy key may be set there)."""
        code, url = self._run(["git", "-C", str(self.root), "remote", "get-url", "origin"])
        if code != 0:
            return "", ""
        _, ssh = self._run(["git", "-C", str(self.root), "config", "--get", "core.sshCommand"])
        return url.decode().strip(), ssh.decode().strip()

    def _fetch(self) -> None:
        url, ssh = self._origin()
        if not url:
            self.last_error = "SpoolSync isn't running from a git copy"
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        if not (self.repo / "HEAD").exists():
            if self._run(["git", "init", "-q", "--bare", str(self.repo)])[0] != 0:
                self.last_error = "couldn't create the app cache"
                return
        if ssh:
            self._git("config", "core.sshCommand", ssh)
        code, out = self._git("fetch", "-q", "--depth", "1", url, f"+refs/heads/{BRANCH}:refs/heads/{BRANCH}")
        if code != 0:
            text = out.decode(errors="replace").strip()
            self.last_error = ("no app build yet" if "couldn't find remote ref" in text
                               else f"fetch failed: {text[-200:]}")
            return
        code, data = self._git("show", f"{BRANCH}:{APK}")
        if code != 0 or not data:
            self.last_error = f"{APK} missing on the {BRANCH} branch"
            return
        tmp = self.apk_path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(self.apk_path)
        code, version = self._git("show", f"{BRANCH}:version.txt")
        self.version_path.write_text(version.decode().strip() if code == 0 else "")
        self._git("reflog", "expire", "--expire=now", "--all")
        self._git("gc", "-q", "--prune=now")
        self.last_error = ""

    def refresh(self, force: bool = False) -> Path | None:
        """The newest APK on disk, fetching it again at most every MAX_AGE seconds."""
        with self._lock:
            now = self._clock()
            if force or self._fetched_at is None or now - self._fetched_at >= MAX_AGE:
                self._fetched_at = now
                self._fetch()
        return self.apk_path if self.apk_path.exists() else None

    def info(self) -> dict:
        path = self.refresh()
        version = self.version_path.read_text().strip() if self.version_path.exists() else ""
        return {
            "available": path is not None,
            "version": version,
            "size": path.stat().st_size if path else 0,
            "url": f"/app/{APK}",
            "error": self.last_error,
        }
