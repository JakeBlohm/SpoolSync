(function () {
  const SS = window.SS;
  let spools = [];
  let presets = [];
  let currentEditId = null;
  let currentWeighId = null;
  let currentMoveId = null;
  let searchTimer = null;

  function $(id) {
    return document.getElementById(id);
  }

  function presetById(id) {
    return presets.find((preset) => String(preset.id) === String(id)) || null;
  }

  function safeColour(value, fallback) {
    return typeof value === "string" && /^#[0-9a-fA-F]{6}$/.test(value) ? value.toLowerCase() : fallback;
  }

  function spoolLabel(spool) {
    if (spool.label) return spool.label;
    if (spool.name) return spool.name;
    const preset = presetById(spool.preset_id);
    const parts = [
      spool.brand || (preset && preset.brand),
      spool.material || (preset && preset.material),
      spool.colour_name,
    ].filter(Boolean);
    return parts.length ? parts.join(" ") : "Spool " + spool.id;
  }

  function spoolMaterial(spool) {
    if (spool.material) return spool.material;
    const preset = presetById(spool.preset_id);
    return preset && preset.material ? preset.material : "";
  }

  function spoolColour(spool) {
    const preset = presetById(spool.preset_id);
    return safeColour(spool.colour_hex, safeColour(preset && preset.colour_hex, "#ccc"));
  }

  function remainingG(spool) {
    const value = spool.remaining_g;
    return value === null || value === undefined ? 0 : Number(value) || 0;
  }

  function isLow(spool) {
    if (spool.low !== null && spool.low !== undefined) return Boolean(spool.low);
    const threshold = Number(spool.low_threshold_g);
    return Number.isFinite(threshold) && remainingG(spool) <= threshold;
  }

  function percent(spool) {
    const value = Number(spool.percent);
    if (!Number.isFinite(value)) return 0;
    return Math.max(0, Math.min(100, value));
  }

  function ensureTableHeaders() {
    const table = document.querySelector(".table-wrap table");
    if (!table || !table.tHead || !table.tHead.rows.length) return;
    const headRow = table.tHead.rows[0];

    const hasHeader = (text) =>
      Array.from(headRow.cells).some((cell) => cell.textContent.trim() === text);

    const insertBeforeActions = (th) => {
      const actionsIndex = Array.from(headRow.cells).findIndex(
        (cell) => cell.textContent.trim() === "Actions"
      );
      if (actionsIndex >= 0) headRow.insertBefore(th, headRow.cells[actionsIndex]);
      else headRow.append(th);
    };

    if (!hasHeader("Location")) insertBeforeActions(SS.el("th", {}, "Location"));
    if (!hasHeader("Moisture")) insertBeforeActions(SS.el("th", {}, "Moisture"));
  }

  async function loadPresets() {
    presets = await SS.api("/api/presets");
    const matSel = $("filter-material");
    const brandSel = $("filter-brand");
    const addPresetSel = $("add-preset");

    const mats = [...new Set(presets.map((p) => p.material).filter(Boolean))].sort();
    const brands = [...new Set(presets.map((p) => p.brand).filter(Boolean))].sort();

    mats.forEach((m) => matSel.append(SS.el("option", { value: m }, m)));
    brands.forEach((b) => brandSel.append(SS.el("option", { value: b }, b)));

    addPresetSel.textContent = "";
    if (!presets.length) {
      const option = SS.el("option", { value: "" }, "No presets");
      option.disabled = true;
      addPresetSel.append(option);
    } else {
      presets.forEach((p) =>
        addPresetSel.append(SS.el("option", { value: String(p.id) }, p.name || "Preset " + p.id))
      );
    }
  }

  async function loadSpools() {
    SS.clearError();
    const params = new URLSearchParams();
    const q = $("filter-q").value.trim();
    const mat = $("filter-material").value;
    const brand = $("filter-brand").value;
    const low = $("filter-low").checked;
    const archived = $("filter-archived").checked;

    if (q) params.set("q", q);
    if (mat) params.set("material", mat);
    if (brand) params.set("brand", brand);
    if (low) params.set("low", "1");
    if (archived) params.set("archived", "1");

    const query = params.toString();
    spools = await SS.api("/api/spools" + (query ? "?" + query : ""));
    renderTable();
    openSpoolFromHash();
  }

  function openSpoolFromHash() {
    const match = /^#spool-(\d+)$/.exec(location.hash);
    if (!match) return;
    const spool = spools.find((item) => Number(item.id) === Number(match[1]));
    if (spool) openEdit(spool);
  }

  function renderTable() {
    ensureTableHeaders();
    const tbody = $("spools-tbody");
    while (tbody.firstChild) tbody.removeChild(tbody.firstChild);

    const table = document.querySelector(".table-wrap table");
    const colspan =
      table && table.tHead && table.tHead.rows.length
        ? String(table.tHead.rows[0].cells.length)
        : "8";

    if (!spools.length) {
      tbody.append(SS.el("tr", {}, SS.el("td", { colspan }, "No spools found")));
      return;
    }

    spools.forEach((spool) => {
      const pct = percent(spool);
      const low = isLow(spool);

      const bar = SS.el("div", { class: low ? "bar low" : "bar" });
      const fill = SS.el("span", { class: low ? "low" : "" });
      fill.style.width = Math.round(pct) + "%";
      bar.append(fill);

      const swatch = SS.el("div", { class: "swatch sm" });
      swatch.style.background = spoolColour(spool);

      const actions = SS.el("div", {});
      actions.style.display = "flex";
      actions.style.flexWrap = "wrap";
      actions.style.gap = "6px";
      actions.append(
        SS.el("button", { class: "btn", type: "button", onclick: () => openMove(spool) }, "Move"),
        SS.el("button", { class: "btn", type: "button", onclick: () => loadSpool(spool) }, "Load"),
        SS.el("button", { class: "btn", type: "button", onclick: () => unloadSpool(spool) }, "Unload"),
        SS.el("button", { class: "btn", type: "button", onclick: () => openWeigh(spool) }, "Weigh"),
        SS.el("button", { class: "btn", type: "button", onclick: () => openEdit(spool) }, "Edit"),
        SS.el("button", { class: "btn", type: "button", onclick: () => archiveSpool(spool) }, "Archive")
      );

      const label = spoolLabel(spool) + (spool.archived ? " (archived)" : "");
      const place = spool.place || {};
      const placeLabel = place.label ? String(place.label) : "";
      const locationNote = spool.location ? String(spool.location) : "";
      const locationCell = SS.el("td", {});
      if (placeLabel) locationCell.append(SS.el("span", {}, placeLabel));
      if (locationNote && locationNote !== placeLabel) {
        if (placeLabel) locationCell.append(SS.el("span", { class: "meta" }, " · "));
        locationCell.append(SS.el("span", {}, locationNote));
      }

      tbody.append(
        SS.el(
          "tr",
          {},
          SS.el("td", {}, swatch),
          SS.el("td", {}, label),
          SS.el("td", {}, spoolMaterial(spool)),
          SS.el("td", {}, SS.el("div", {}, SS.grams(remainingG(spool)), bar)),
          SS.el("td", {}, Math.round(pct) + "%"),
          locationCell,
          SS.el("td", {}, SS.moistureBadge(spool)),
          SS.el("td", {}, actions)
        )
      );
    });
  }

  function applyAddPresetDefaults() {
    const preset = presetById($("add-preset").value);
    if (!preset) return;
    $("add-colour").value = safeColour(preset.colour_hex, "#000000");
    const net = Number(preset.net_weight_g);
    if (Number.isFinite(net) && net > 0) $("add-remaining").value = String(net);
  }

  let addPicker = null;
  let editPicker = null;
  let movePicker = null;

  async function mountPicker(boxId, spool) {
    const box = $(boxId);
    while (box.firstChild) box.removeChild(box.firstChild);
    const storage = (await SS.api("/api/storage")) || {};
    const picker = SS.placeSelect(storage, spool ? spool.place : null, spool ? spool.id : null);
    box.append(picker.element);
    return picker;
  }

  async function openAdd() {
    $("form-add").reset();
    try {
      addPicker = await mountPicker("add-place", null);
    } catch (err) {
      SS.showError(err.message);
    }
    const addPresetSel = $("add-preset");
    if (!addPresetSel.value && presets.length) addPresetSel.value = String(presets[0].id);
    applyAddPresetDefaults();
    $("dlg-add").showModal();
  }

  async function submitAdd(event) {
    event.preventDefault();
    try {
      const remaining = $("add-remaining").value;
      const created = await SS.api("/api/spools", {
        method: "POST",
        body: {
          preset_id: Number($("add-preset").value),
          colour_hex: $("add-colour").value,
          colour_name: $("add-colour-name").value.trim(),
          remaining_g: remaining === "" ? null : Number(remaining),
          notes: $("add-notes").value.trim(),
        },
      });
      if (addPicker && created && created.id) {
        const place = addPicker.value();
        if (place.slot_id || place.group_id) {
          await SS.api("/api/spools/" + created.id + "/move", { method: "POST", body: place });
        }
      }
      $("dlg-add").close();
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  let weighSpool = null;

  function openWeigh(spool) {
    currentWeighId = spool.id;
    weighSpool = spool;
    $("dlg-weigh").setAttribute("data-spool-id", String(spool.id));
    $("weigh-spool").textContent = spoolLabel(spool) + " - now " + SS.grams(spool.remaining_g);
    $("weigh-gross").value = "";
    $("weigh-filament-only").checked = false;
    $("weigh-empty").value = spool.empty_spool_g !== undefined ? String(spool.empty_spool_g) : "";
    $("weigh-empty-note").textContent = spool.empty_spool_custom
      ? "Empty spool weight set for this spool."
      : "From the " + (spool.preset_name || "preset") + " preset - change it if your empty spool weighs differently; it's remembered for this spool.";
    updateWeighPreview();
    $("dlg-weigh").showModal();
  }

  function updateWeighPreview() {
    const filamentOnly = $("weigh-filament-only").checked;
    $("weigh-empty-label").hidden = filamentOnly;
    $("weigh-empty-note").hidden = filamentOnly;
    const gross = Number($("weigh-gross").value);
    const empty = Number($("weigh-empty").value) || 0;
    const out = $("weigh-result");
    if ($("weigh-gross").value === "" || !Number.isFinite(gross)) {
      out.textContent = "";
      return;
    }
    const net = filamentOnly ? gross : Math.max(0, gross - empty);
    out.textContent = filamentOnly
      ? "Filament left: " + Math.round(net) + " g"
      : Math.round(gross) + " g - " + Math.round(empty) + " g empty spool = " + Math.round(net) + " g filament left";
  }

  async function submitWeigh(event) {
    event.preventDefault();
    try {
      const gross = Number($("weigh-gross").value);
      if (!Number.isFinite(gross) || gross < 0) throw new Error("Enter the weight in grams");
      const filamentOnly = $("weigh-filament-only").checked;
      const body = { gross_g: gross, filament_only: filamentOnly };
      const empty = $("weigh-empty").value;
      if (!filamentOnly && empty !== "" && weighSpool && Number(empty) !== Number(weighSpool.empty_spool_g)) {
        body.empty_spool_g = Number(empty);
      }
      await SS.api("/api/spools/" + currentWeighId + "/weigh", { method: "POST", body });
      $("dlg-weigh").close();
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function openEdit(spool) {
    currentEditId = spool.id;
    $("dlg-edit").setAttribute("data-spool-id", String(spool.id));
    $("edit-colour").value = safeColour(spool.colour_hex, "#000000");
    $("edit-colour-name").value = spool.colour_name || "";
    $("edit-notes").value = spool.notes || "";
    $("edit-low").value = spool.low_threshold_g === null || spool.low_threshold_g === undefined ? "" : String(spool.low_threshold_g);
    try {
      editPicker = await mountPicker("edit-place", spool);
    } catch (err) {
      SS.showError(err.message);
    }
    $("dlg-edit").showModal();
  }

  async function submitEdit(event) {
    event.preventDefault();
    try {
      const body = {
        colour_hex: $("edit-colour").value,
        colour_name: $("edit-colour-name").value.trim(),
        notes: $("edit-notes").value.trim(),
      };
      const low = $("edit-low").value;
      if (low !== "") body.low_threshold_g = Number(low);

      await SS.api("/api/spools/" + currentEditId, { method: "PATCH", body });
      if (editPicker && editPicker.changed()) {
        await SS.api("/api/spools/" + currentEditId + "/move", { method: "POST", body: editPicker.value() });
      }
      $("dlg-edit").close();
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function archiveSpool(spool) {
    if (!window.confirm("Archive " + spoolLabel(spool) + "?")) return;
    try {
      await SS.api("/api/spools/" + spool.id, { method: "DELETE" });
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function openMove(spool) {
    currentMoveId = spool.id;
    $("move-dialog").setAttribute("data-spool-id", String(spool.id));
    try {
      movePicker = await mountPicker("move-place", spool);
      $("move-dialog").showModal();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function submitMove() {
    if (!currentMoveId || !movePicker) return;
    try {
      if (movePicker.changed()) {
        await SS.api("/api/spools/" + currentMoveId + "/move", { method: "POST", body: movePicker.value() });
      }
      $("move-dialog").close();
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }


  async function loadSpool(spool) {
    try {
      await SS.loadSpool(spool.id);
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function unloadSpool(spool) {
    try {
      await SS.api("/api/spools/" + spool.id + "/unload", {
        method: "POST",
        body: { slot_id: null },
      });
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  function bindEvents() {
    $("filter-q").addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        loadSpools().catch((err) => SS.showError(err.message));
      }, 200);
    });

    ["filter-material", "filter-brand", "filter-low", "filter-archived"].forEach((id) => {
      $(id).addEventListener("change", () => {
        loadSpools().catch((err) => SS.showError(err.message));
      });
    });

    $("btn-add-spool").addEventListener("click", openAdd);
    ["weigh-gross", "weigh-empty", "weigh-filament-only"].forEach((id) => {
      $(id).addEventListener("input", updateWeighPreview);
      $(id).addEventListener("change", updateWeighPreview);
    });
    $("add-cancel").addEventListener("click", () => $("dlg-add").close());
    $("weigh-cancel").addEventListener("click", () => $("dlg-weigh").close());
    $("edit-cancel").addEventListener("click", () => $("dlg-edit").close());
    $("move-confirm").addEventListener("click", submitMove);
    $("move-cancel").addEventListener("click", () => $("move-dialog").close());

    $("form-add").addEventListener("submit", submitAdd);
    $("form-weigh").addEventListener("submit", submitWeigh);
    $("form-edit").addEventListener("submit", submitEdit);
    $("add-preset").addEventListener("change", applyAddPresetDefaults);
  }

  async function init() {
    try {
      bindEvents();
      await loadPresets();
      await loadSpools();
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
