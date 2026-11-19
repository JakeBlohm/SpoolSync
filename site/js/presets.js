(function () {
  const SS = window.SS;
  let presets = [];
  let editingPresetId = null;

  function $(id) {
    return document.getElementById(id);
  }

  function safeColour(value, fallback) {
    return typeof value === "string" && /^#[0-9a-fA-F]{6}$/.test(value) ? value.toLowerCase() : fallback;
  }

  function numberText(value) {
    if (value === null || value === undefined || value === "") return "";
    const n = Number(value);
    return Number.isFinite(n) ? String(n) : String(value);
  }

  function tempText(preset) {
    const parts = [preset.nozzle_temp, preset.bed_temp]
      .filter((value) => value !== undefined && value !== null && value !== "")
      .map(numberText);
    return parts.join(" / ");
  }

  function cfsText(preset) {
    const material = preset.cfs_material_code;
    const vendor = preset.cfs_vendor_code;
    if (material && vendor) return material + " / " + vendor;
    if (material) return material;
    if (vendor) return vendor;
    return "";
  }

  function cfsBadge(preset) {
    if (preset.cfs_verified) {
      return SS.el("span", { class: "badge muted" }, "Verified");
    }
    return SS.el(
      "span",
      { class: "badge warn", title: "Code is a guess - check it on the printer" },
      "Unverified"
    );
  }

  function openCodeDialog(preset) {
    editingPresetId = preset.id;
    $("code-material").value = preset.cfs_material_code || "";
    $("code-vendor").value = preset.cfs_vendor_code || "";
    $("code-verified").checked = Boolean(preset.cfs_verified);
    $("code-moisture").value =
      preset.moisture_rate === null || preset.moisture_rate === undefined ? "" : String(preset.moisture_rate);
    $("code-dialog").showModal();
  }

  async function submitCode(event) {
    event.preventDefault();
    try {
      const moistureValue = $("code-moisture").value.trim();
      await SS.api(`/api/presets/${editingPresetId}`, {
        method: "PATCH",
        body: {
          cfs_material_code: $("code-material").value.trim().toUpperCase(),
          cfs_vendor_code: $("code-vendor").value.trim().toUpperCase(),
          cfs_verified: $("code-verified").checked,
          moisture_rate: moistureValue === "" ? null : Number(moistureValue),
        },
      });
      $("code-dialog").close();
      await loadPresets();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  function addMetaNote() {
    const toolbar = document.querySelector(".toolbar");
    if (!toolbar) return;
    const existing = toolbar.nextElementSibling;
    if (existing && existing.tagName === "P" && existing.classList.contains("meta")) return;
    toolbar.insertAdjacentElement(
      "afterend",
      SS.el(
        "p",
        { class: "meta" },
        "Unverified CFS codes are guesses - the printer may show the wrong material until you correct them."
      )
    );
  }

  function renderTable() {
    const tbody = $("presets-tbody");
    while (tbody.firstChild) tbody.removeChild(tbody.firstChild);

    if (!presets.length) {
      tbody.append(SS.el("tr", {}, SS.el("td", { colspan: "11" }, "No presets found")));
      return;
    }

    presets.forEach((preset) => {
      const swatch = SS.el("div", { class: "swatch sm" });
      swatch.style.background = safeColour(preset.colour_hex, "#ccc");

      tbody.append(
        SS.el(
          "tr",
          {},
          SS.el("td", {}, preset.name || "Preset " + preset.id),
          SS.el("td", {}, preset.brand || ""),
          SS.el("td", {}, preset.material || ""),
          SS.el("td", {}, numberText(preset.density_g_cm3)),
          SS.el("td", {}, numberText(preset.net_weight_g)),
          SS.el("td", {}, numberText(preset.spool_weight_g)),
          SS.el("td", {}, tempText(preset)),
          SS.el("td", {}, cfsText(preset), " ", cfsBadge(preset)),
          SS.el("td", {}, swatch),
          SS.el("td", {}, numberText(preset.moisture_rate)),
          SS.el(
            "td",
            {},
            SS.el("button", { class: "btn", onclick: () => openCodeDialog(preset) }, "Edit code")
          )
        )
      );
    });
  }

  async function loadPresets() {
    SS.clearError();
    presets = await SS.api("/api/presets");
    renderTable();
  }

  function openAdd() {
    $("form-add-preset").reset();
    $("p-colour").value = "#000000";
    $("dlg-add-preset").showModal();
  }

  async function submitAdd(event) {
    event.preventDefault();
    try {
      const body = {
        name: $("p-name").value.trim(),
        brand: $("p-brand").value.trim(),
        material: $("p-material").value.trim(),
        colour_hex: $("p-colour").value,
      };

      const numericFields = [
        ["p-density", "density_g_cm3"],
        ["p-net-weight", "net_weight_g"],
        ["p-empty-spool", "spool_weight_g"],
        ["p-nozzle-temp", "nozzle_temp"],
        ["p-bed-temp", "bed_temp"],
      ];

      numericFields.forEach(([id, key]) => {
        const value = $(id).value;
        if (value !== "") body[key] = Number(value);
      });

      const cfsMaterial = $("p-cfs-material").value.trim();
      const cfsVendor = $("p-cfs-vendor").value.trim();
      if (cfsMaterial) body.cfs_material_code = cfsMaterial;
      if (cfsVendor) body.cfs_vendor_code = cfsVendor;

      await SS.api("/api/presets", { method: "POST", body });
      $("dlg-add-preset").close();
      await loadPresets();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function handleImport(event) {
    const input = event.target;
    const file = input.files && input.files[0];
    if (!file) return;

    try {
      const text = await file.text();
      let data = JSON.parse(text);

      if (!Array.isArray(data)) {
        if (data && Array.isArray(data.presets)) data = data.presets;
        else throw new Error("Import file must contain a JSON list of presets");
      }

      await SS.api("/api/presets/import", { method: "POST", body: data });
      input.value = "";
      await loadPresets();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  function bindEvents() {
    $("btn-add-preset").addEventListener("click", openAdd);
    $("preset-cancel").addEventListener("click", () => $("dlg-add-preset").close());
    $("form-add-preset").addEventListener("submit", submitAdd);
    $("import-file").addEventListener("change", handleImport);
    $("code-cancel").addEventListener("click", () => $("code-dialog").close());
    $("code-form").addEventListener("submit", submitCode);
  }

  async function init() {
    try {
      addMetaNote();
      bindEvents();
      await loadPresets();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
