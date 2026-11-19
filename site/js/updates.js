// Settings > Updates: show the running version, check GitHub, update, roll back.
(function () {
  const SS = window.SS;
  const $ = (id) => document.getElementById(id);

  function when(iso) {
    return iso ? String(iso).replace("T", " ").slice(0, 16) : "";
  }

  function commitText(c) {
    return c ? c.subject + " (" + c.sha + ", " + when(c.date) + ")" : "unknown";
  }

  function show(version, check) {
    const body = $("updates-body");
    const list = $("updates-list");
    while (list.firstChild) list.removeChild(list.firstChild);
    if (!version || !version.enabled) {
      body.textContent = (version && version.reason) || "Updates are off.";
      $("update-check").hidden = true;
      $("update-now").hidden = true;
      $("update-rollback").hidden = true;
      return;
    }
    const lines = ["Running: " + commitText(version.current)];
    const c = check || version.last_check;
    if (c) {
      if (!c.ok) lines.push(c.message || "Check failed");
      else if (!c.available) lines.push("Up to date (checked " + when(c.checked_at) + ")");
      else lines.push(c.available + " update(s) available" + (c.message ? " - " + c.message : ""));
      (c.commits || []).forEach((x) => list.append(SS.el("li", {}, x.subject)));
    }
    body.textContent = lines.join(" · ");
    $("update-now").hidden = !(c && c.ok && c.available && c.can_update);
    $("update-rollback").hidden = !version.previous;
    if (version.previous) $("update-rollback").title = "Back to: " + commitText(version.previous);
  }

  async function refresh(check) {
    const version = await SS.api("/api/system/version");
    show(version, check);
  }

  async function waitForRestart() {
    $("updates-body").textContent = "Restarting…";
    const start = Date.now();
    await new Promise((r) => setTimeout(r, 3000));
    while (Date.now() - start < 120000) {
      try {
        const res = await fetch("/api/health", { cache: "no-store" });
        if (res.ok) {
          location.reload();
          return;
        }
      } catch (e) {
        // still restarting
      }
      await new Promise((r) => setTimeout(r, 2000));
    }
    SS.showError("SpoolSync didn't come back within 2 minutes - check it on the server.");
  }

  async function act(path, confirmText) {
    if (confirmText && !window.confirm(confirmText)) return;
    try {
      SS.clearError();
      const r = await SS.api(path, { method: "POST" });
      if (r && r.ok) {
        await waitForRestart();
      } else {
        SS.showError((r && r.message) || "Didn't work");
        await refresh();
      }
    } catch (e) {
      SS.showError(e.message);
    }
  }

  function bind() {
    $("update-check").addEventListener("click", async () => {
      try {
        SS.clearError();
        $("updates-body").textContent = "Checking GitHub…";
        const check = await SS.api("/api/system/check", { method: "POST" });
        await refresh(check);
      } catch (e) {
        SS.showError(e.message);
      }
    });
    $("update-now").addEventListener("click", () =>
      act("/api/system/update", "Update SpoolSync now? It restarts for a few seconds.")
    );
    $("update-rollback").addEventListener("click", () =>
      act("/api/system/rollback", "Go back to the version before the last update?")
    );
    refresh().catch((e) => SS.showError(e.message));
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bind);
  else bind();
})();
