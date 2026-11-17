(function () {
  const SS = window.SS;
  let presets = [];

  function $(id) {
    return document.getElementById(id);
  }

  function firstKey(obj, keys) {
    for (const key of keys) {
      if (obj && Object.prototype.hasOwnProperty.call(obj, key)) return key;
    }
    return keys[0];
  }

  function valueFor(obj, keys) {
    for (const key of keys) {
      if (obj && obj[key] !== undefined && obj[key] !== null && obj[key] !== "") return obj[key];
    }
    return "";
  }

  function safeColour(value, fallback) {
    return typeof value === "string" && /^#[0-9a-fA-F]{6}$/.test(value) ? value.toLowerCase() : fallback;
  }

  function numberText(value) {
    if (value === null || value === undefined || value === "") return "";
    const n = Number(value);
    return Number.isFinite(n) ? String(n) : String(value);
  }

  function densityKey() {
    return firstKey(presets[0], ["density_g_cm3", "density"]);
  }

  function netKey() {
    return firstKey(presets[0], ["net_g", "net_weight_g", "net_weight"]);
  }

  function emptySpoolKey() {
    return firstKey(presets[0], ["empty_spool_g", "empty_spool_weight_g", "empty_spool"]);
  }

  function nozzleKey() {
    return firstKey(presets[0], ["nozzle_temp_c", "nozzle_temp"]);
  }

  function bedKey() {
    return firstKey(presets[0], ["bed_temp_c", "bed_temp"]);
  }

  function cfsMaterialKey() {
    return firstKey(presets[0], ["cfs_material_code", "material_code"]);
  }

  function cfsVendorKey() {
    return firstKey(presets[0], ["cfs_vendor_code", "vendor_code"]);
  }

  function colourKey() {
    return firstKey(presets[0], ["colour_hex", "color_hex"]);
  }

  function tempText(preset) {
    const parts = [
      valueFor(preset, ["nozzle_temp_c", "nozzle_temp"]),
      valueFor(preset, ["bed_temp_c", "bed_temp"]),
    ]
      .filter((value) => value !== "")
      .map(numberText);
    return parts.join(" / ");
  }

  function cfsText(preset) {
    const material = valueFor(preset, ["cfs_material_code", "material_code"]);
    const vendor = valueFor(preset, ["cfs_vendor_code", "vendor_code"]);
    if (material && vendor) return material + " / " + vendor;
    return material || vendor;
  }

  function renderTable() {
    const tbody = $("presets-tbody");
    while (tbody.firstChild) tbody.removeChild(tbody.firstChild);

    if (!presets.length) {
      tbody.append(SS.el("tr", {}, SS.el("td", { colspan: "9" }, "No presets found")));
      return;
    }

    presets.forEach((preset) => {
      const swatch = SS.el("div", { class: "swatch sm" });
      swatch.style.background = safeColour(valueFor(preset, ["colour_hex", "color_hex"]), "#ccc");

      tbody.append(
        SS.el(
          "tr",
          {},
          SS.el("td", {}, preset.name || "Preset " + preset.id),
          SS.el("td", {}, preset.brand || ""),
          SS.el("td", {}, preset.material || ""),
          SS.el("td", {}, numberText(valueFor(preset, ["density_g_cm3", "density"]))),
          SS.el("td", {}, numberText(valueFor(preset, ["net_g", "net_weight_g", "net_weight"]))),
          SS.el("td", {}, numberText(valueFor(preset, ["empty_spool_g", "empty_spool_weight_g", "empty_spool"]))),
          SS.el("td", {}, tempText(preset)),
          SS.el("td", {}, cfsText(preset)),
          SS.el("td", {}, swatch)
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
        [colourKey()]: $("p-colour").value,
      };

      const numericFields = [
        ["p-density", densityKey()],
        ["p-net-weight", netKey()],
        ["p-empty-spool", emptySpoolKey()],
        ["p-nozzle-temp", nozzleKey()],
        ["p-bed-temp", bedKey()],
      ];

      numericFields.forEach(([id, key]) => {
        const value = $(id).value;
        if (value !== "") body[key] = Number(value);
      });

      const cfsMaterial = $("p-cfs-material").value.trim();
      const cfsVendor = $("p-cfs-vendor").value.trim();
      if (cfsMaterial) body[cfsMaterialKey()] = cfsMaterial;
      if (cfsVendor) body[cfsVendorKey()] = cfsVendor;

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
  }

  async function init() {
    try {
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
