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
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
