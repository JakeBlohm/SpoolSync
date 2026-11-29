"""Self-update from GitHub: check for new commits, fast-forward, reinstall deps, restart.

SpoolSync in CT 102 is a git clone of the repo's default branch (main). If that branch is
renamed on GitHub, check() follows the rename to the new default branch by itself. The update
button does what the `pct exec 102 -- git pull ...` command used to:
- only ever fast-forwards (refuses if anything was changed by hand in the clone)
- remembers the commit it updated from, so Roll back can return to it once
- restarts via systemd (`systemd-run`) when running as a service, else exits non-zero so the
  service manager restarts it. Database migrations run on start as usual.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREVIOUS_FILE = "spoolsync-previous"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Updater:
    def __init__(self, root: Path = ROOT, run=None, restart=None, remote: str = "origin"):
        self.root = Path(root)
        self.remote = remote
        self._run = run or self._default_run
        self._restart = restart or self._default_restart
        self.last_check: dict | None = None
        self._lock = threading.Lock()

    # ---- plumbing
    def _default_run(self, args: list[str], timeout: int = 60) -> tuple[int, str]:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        try:
            p = subprocess.run(args, cwd=self.root, capture_output=True, text=True,
                               timeout=timeout, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 1, str(exc)
        return p.returncode, (p.stdout + p.stderr).strip()

    def _git(self, *args: str, timeout: int = 60) -> tuple[int, str]:
        return self._run(["git", *args], timeout)

    def _out(self, *args: str) -> str:
        code, out = self._git(*args)
        return out if code == 0 else ""

    @staticmethod
    def _default_restart() -> None:
        def later():
            import time

            time.sleep(1.5)
            if os.environ.get("INVOCATION_ID") and shutil.which("systemd-run"):
                # running as a systemd service: restart it cleanly from outside this process
                subprocess.run(["systemd-run", "--collect", "--unit=spoolsync-restart",
                                "systemctl", "restart", "spoolsync"], capture_output=True)
            else:
                os._exit(75)  # non-zero: Restart=on-failure / a container restart policy brings it back

        threading.Thread(target=later, daemon=True).start()

    @property
    def enabled(self) -> bool:
        return (self.root / ".git").exists() and shutil.which("git") is not None

    def _previous_path(self) -> Path:
        return self.root / ".git" / PREVIOUS_FILE

    def branch(self) -> str:
        return self._out("rev-parse", "--abbrev-ref", "HEAD") or "main"

    def _follow_renamed_branch(self) -> bool:
        """If our branch is gone from GitHub (e.g. overnight-main renamed to main), switch the
        local branch to the remote's default branch. Only when that branch contains HEAD, so it
        can never jump to unrelated history. Returns True if it switched."""
        code, out = self._git("ls-remote", "--symref", self.remote, "HEAD", timeout=90)
        if code != 0:
            return False
        default = ""
        for line in out.splitlines():
            if line.startswith("ref: refs/heads/") and line.endswith("\tHEAD"):
                default = line[len("ref: refs/heads/"):-len("\tHEAD")]
        old = self.branch()
        if not default or default == old:
            return False
        if self._git("fetch", "-q", self.remote, default, timeout=90)[0] != 0:
            return False
        if self._git("merge-base", "--is-ancestor", "HEAD", f"{self.remote}/{default}")[0] != 0:
            return False
        if self._git("branch", "-m", old, default)[0] != 0:
            return False
        self._git("branch", f"--set-upstream-to={self.remote}/{default}", default)
        self._git("remote", "set-head", self.remote, default)
        return True

    def _upstream(self) -> str:
        return f"{self.remote}/{self.branch()}"

    def _commit(self, ref: str) -> dict | None:
        out = self._out("log", "-1", "--format=%h%x1f%s%x1f%cI", ref)
        if not out:
            return None
        sha, subject, when = (out.split("\x1f") + ["", "", ""])[:3]
        return {"sha": sha, "subject": subject, "date": when}

    def _dirty(self) -> bool:
        return bool(self._out("status", "--porcelain", "--untracked-files=no"))

    # ---- public
    def version(self) -> dict:
        if not self.enabled:
            return {"enabled": False, "reason": "not running from a git copy"}
        prev = self._previous_path()
        return {
            "enabled": True,
            "branch": self.branch(),
            "current": self._commit("HEAD"),
            "previous": self._commit(prev.read_text().strip()) if prev.exists() else None,
            "last_check": self.last_check,
        }

    def check(self) -> dict:
        if not self.enabled:
            return {"enabled": False, "reason": "not running from a git copy"}
        branch = self.branch()
        code, out = self._git("fetch", "-q", self.remote, branch, timeout=90)
        if code != 0 and self._follow_renamed_branch():
            code, out = self._git("fetch", "-q", self.remote, self.branch(), timeout=90)
        if code != 0:
            result = {"ok": False, "checked_at": _now(), "message": "couldn't reach GitHub: " + out[-200:]}
        else:
            upstream = self._upstream()
            behind = self._out("rev-list", "--count", f"HEAD..{upstream}") or "0"
            log = self._out("log", "--format=%h%x1f%s%x1f%cI", "-30", f"HEAD..{upstream}")
            commits = []
            for line in log.splitlines():
                sha, subject, when = (line.split("\x1f") + ["", "", ""])[:3]
                commits.append({"sha": sha, "subject": subject, "date": when})
            can_ff = self._git("merge-base", "--is-ancestor", "HEAD", upstream)[0] == 0
            result = {
                "ok": True,
                "checked_at": _now(),
                "available": int(behind),
                "commits": commits,
                "can_update": can_ff and not self._dirty(),
                "message": "" if can_ff else "this copy has changes GitHub doesn't - update by hand",
            }
            if self._dirty():
                result["message"] = "files were changed by hand in this copy - update by hand"
        self.last_check = result
        return result

    def update(self) -> dict:
        with self._lock:
            check = self.check()
            if not check.get("ok"):
                return {"ok": False, "message": check.get("message", "check failed")}
            if not check.get("available"):
                return {"ok": False, "message": "already up to date"}
            if not check.get("can_update"):
                return {"ok": False, "message": check.get("message")}
            before = self._out("rev-parse", "HEAD")
            reqs_before = self._reqs()
            code, out = self._git("merge", "-q", "--ff-only", self._upstream())
            if code != 0:
                return {"ok": False, "message": "update failed: " + out[-300:]}
            self._previous_path().write_text(before + "\n")
            # pip takes a while on the 1-core container - only run it when requirements changed
            # ... or when something listed isn't installed (an earlier update's pip failed or was skipped)
            need_pip = self._reqs() != reqs_before or bool(self.missing_requirements())
            pip_ok, pip_out = self._pip() if need_pip else (True, "")
            self.last_check = None
            self._restart()
            return {
                "ok": True,
                "updated_to": self._commit("HEAD"),
                "updated_from": self._commit(before),
                "pip_ok": pip_ok,
                "message": "Updated - restarting" + ("" if pip_ok else " (installing requirements failed: "
                                                     + pip_out[-200:] + ")"),
            }

    def rollback(self) -> dict:
        with self._lock:
            prev = self._previous_path()
            if not prev.exists():
                return {"ok": False, "message": "nothing to roll back to"}
            if self._dirty():
                return {"ok": False, "message": "files were changed by hand in this copy - roll back by hand"}
            target = prev.read_text().strip()
            current = self._out("rev-parse", "HEAD")
            code, out = self._git("reset", "-q", "--hard", target)
            if code != 0:
                return {"ok": False, "message": "roll back failed: " + out[-300:]}
            prev.unlink()
            self._pip()
            self.last_check = None
            self._restart()
            return {"ok": True, "rolled_back_to": self._commit("HEAD"), "from": self._commit(current),
                    "message": "Rolled back - restarting (Update will offer the newer version again)"}

    def _reqs(self) -> str:
        req = self.root / "requirements.txt"
        return req.read_text() if req.exists() else ""

    def missing_requirements(self) -> list[str]:
        """Packages in requirements.txt that aren't installed in this Python (by name only)."""
        import re
        from importlib import metadata

        missing = []
        for line in self._reqs().splitlines():
            m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", line.split("#", 1)[0])
            if not m:
                continue
            try:
                metadata.version(m.group(1))
            except metadata.PackageNotFoundError:
                missing.append(m.group(1))
        return missing

    def _pip(self) -> tuple[bool, str]:
        req = self.root / "requirements.txt"
        if not req.exists():
            return True, ""
        code, out = self._run([sys.executable, "-m", "pip", "install", "-q", "-r", str(req)], 600)
        return code == 0, out
