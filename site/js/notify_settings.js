// Settings > Phone notifications: which printer events the phone app shows (config section "notify").
(function () {
  "use strict";
  if (!window.SS) return;
  const $ = (id) => document.getElementById(id);
  const KINDS = [
    ["print_done", "Print finished"],
    ["print_failed", "Print failed (printer error)"],
    ["print_cancelled", "Print cancelled"],
    ["paused", "Print paused (filament runout, a pause in the file)"],
    ["spool_low", "A spool goes below its low mark"],
    ["swap_stuck", "A CFS load / unload looks stuck"],
  ];

  async function save(part, msg) {
    try {
      await SS.api("/api/settings", { method: "PUT", body: { notify: part } });
      $("notify-msg").textContent = msg || "Saved.";
    } catch (e) {
      SS.showError(e.message);
    }
  }

  async function init() {
    if (!$("notify-card")) return;
    let cfg = {};
    try {
      cfg = ((await SS.api("/api/settings")) || {}).notify || {};
    } catch (e) {
      SS.showError(e.message);
    }
    const boxes = $("notify-boxes");
    KINDS.forEach(([key, text]) => {
      const box = SS.el("input", { type: "checkbox", id: "notify-" + key });
      box.checked = cfg[key] !== undefined ? !!cfg[key] : key !== "print_cancelled";
      box.addEventListener("change", () => save({ [key]: box.checked }));
      boxes.append(SS.el("label", { class: "check-row" }, box, " " + text));
    });
    const mins = $("notify-stuck-min");
    mins.value = String(cfg.swap_stuck_min || 3);
    mins.addEventListener("change", () => {
      const v = Math.max(1, Math.min(30, Math.round(Number(mins.value) || 3)));
      mins.value = String(v);
      save({ swap_stuck_min: v });
    });
    $("notify-test").addEventListener("click", async () => {
      try {
        await SS.api("/api/notifications/test", { method: "POST" });
        $("notify-msg").textContent = "Sent. It shows on phones with notifications on within a few seconds.";
      } catch (e) {
        SS.showError(e.message);
      }
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
