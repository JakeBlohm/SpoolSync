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

  function moistureBadge(spool) {
    const status = spool && spool.moisture_status ? spool.moisture_status : "ok";
    if (status === "dry") {
      return SS.el("span", { class: "badge badge-dry", title: "Estimate" }, "dry");
    }
    if (status === "needs drying") {
      return SS.el("span", { class: "badge badge-needs-drying", title: "Estimate" }, "needs drying");
    }
    return SS.el("span", { class: "badge badge-ok", title: "Estimate" }, "ok");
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
          SS.el("td", {}, moistureBadge(spool)),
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

  function openAdd() {
    $("form-add").reset();
    const addPresetSel = $("add-preset");
    if (!addPresetSel.value && presets.length) addPresetSel.value = String(presets[0].id);
    applyAddPresetDefaults();
    $("dlg-add").showModal();
  }

  async function submitAdd(event) {
    event.preventDefault();
    try {
      const remaining = $("add-remaining").value;
      await SS.api("/api/spools", {
        method: "POST",
        body: {
          preset_id: Number($("add-preset").value),
          colour_hex: $("add-colour").value,
          colour_name: $("add-colour-name").value.trim(),
          remaining_g: remaining === "" ? null : Number(remaining),
          location: $("add-location").value.trim(),
          notes: $("add-notes").value.trim(),
        },
      });
      $("dlg-add").close();
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  function openWeigh(spool) {
    currentWeighId = spool.id;
    $("dlg-weigh").setAttribute("data-spool-id", String(spool.id));
    $("weigh-gross").value = "";
    $("dlg-weigh").showModal();
  }

  async function submitWeigh(event) {
    event.preventDefault();
    try {
      const gross = Number($("weigh-gross").value);
      if (!Number.isFinite(gross) || gross < 0) throw new Error("Enter a gross weight in grams");
      await SS.api("/api/spools/" + currentWeighId + "/weigh", {
        method: "POST",
        body: { gross_g: gross },
      });
      $("dlg-weigh").close();
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  function openEdit(spool) {
    currentEditId = spool.id;
    $("dlg-edit").setAttribute("data-spool-id", String(spool.id));
    $("edit-colour").value = safeColour(spool.colour_hex, "#000000");
    $("edit-colour-name").value = spool.colour_name || "";
    $("edit-location").value = spool.location || "";
    $("edit-notes").value = spool.notes || "";
    $("edit-low").value = spool.low_threshold_g === null || spool.low_threshold_g === undefined ? "" : String(spool.low_threshold_g);
    $("dlg-edit").showModal();
  }

  async function submitEdit(event) {
    event.preventDefault();
    try {
      const body = {
        colour_hex: $("edit-colour").value,
        colour_name: $("edit-colour-name").value.trim(),
        location: $("edit-location").value.trim(),
        notes: $("edit-notes").value.trim(),
      };
      const low = $("edit-low").value;
      if (low !== "") body.low_threshold_g = Number(low);

      await SS.api("/api/spools/" + currentEditId, { method: "PATCH", body });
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

  async function allStorageSlots() {
    const data = (await SS.api("/api/storage")) || {};
    const slots = [];
    (data.groups || []).forEach((group) => {
      (group.slots || []).forEach((slot) => slots.push(slot));
    });
    (data.standalone || []).forEach((slot) => slots.push(slot));
    return slots;
  }

  async function openMove(spool) {
    currentMoveId = spool.id;
    $("move-dialog").setAttribute("data-spool-id", String(spool.id));
    const select = $("move-slot-select");
    while (select.firstChild) select.removeChild(select.firstChild);

    try {
      const slots = await allStorageSlots();
      if (!slots.length) {
        const option = SS.el("option", { value: "" }, "No slots");
        option.disabled = true;
        select.append(option);
      } else {
        slots.forEach((slot) => {
          let text = slot.label || slot.name || "Slot";
          if (slot.spool && slot.spool.id !== spool.id) {
            text += " (swap with " + spoolLabel(slot.spool) + ")";
          }
          select.append(SS.el("option", { value: String(slot.id) }, text));
        });
      }
      $("move-dialog").showModal();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function submitMove() {
    if (!currentMoveId) return;
    try {
      const raw = $("move-slot-select").value;
      if (raw === "") throw new Error("Choose a destination slot");
      const slotId = Number(raw);
      if (!Number.isFinite(slotId)) throw new Error("Choose a destination slot");

      await SS.api("/api/spools/" + currentMoveId + "/move", {
        method: "POST",
        body: { slot_id: slotId },
      });
      $("move-dialog").close();
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function loadSpool(spool) {
    try {
      await SS.api("/api/spools/" + spool.id + "/load", { method: "POST" });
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
