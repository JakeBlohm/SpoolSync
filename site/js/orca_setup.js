(function () {
  const SS = window.SS;
  const $ = (id) => document.getElementById(id);
  async function init() {
    try {
      const s = await SS.api("/api/orca/setup");
      const base = s.lan_url || location.origin;
      document.querySelectorAll(".orca-host").forEach((el) => (el.textContent = base.replace(/^https?:\/\//, "")));
      $("orca-install").textContent = "irm " + base + "/orca-tools/install.ps1 | iex";
      $("orca-token-note").hidden = !s.token_set;
      $("orca-copy").addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText($("orca-install").textContent);
          $("orca-copy").textContent = "Copied";
        } catch (e) {
          window.prompt("Copy this:", $("orca-install").textContent);
        }
      });
      $("orca-check-copy").addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText($("orca-check-line").textContent);
          $("orca-check-copy").textContent = "Copied";
        } catch (e) {
          window.prompt("Copy this:", $("orca-check-line").textContent);
        }
      });
    } catch (err) {
      SS.showError(err.message);
    }
    initMixTemps();
  }
  async function initMixTemps() {
    const box = $("orca-mix-temps");
    const msg = $("orca-mix-msg");
    if (!box) return;
    try {
      const cfg = await SS.api("/api/settings");
      box.checked = !(cfg && cfg.orca && cfg.orca.mix_temps === false);
    } catch (err) {
      SS.showError(err.message);
    }
    box.addEventListener("change", async () => {
      try {
        await SS.api("/api/settings", { method: "PUT", body: { orca: { mix_temps: box.checked } } });
        msg.textContent = "Saved - Orca gets it with the next filament sync (then restart Orca).";
      } catch (err) {
        box.checked = !box.checked;
        SS.showError(err.message);
      }
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
