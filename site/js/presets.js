(function () {
  const SS = window.SS;
  let presets = [];
  let editing = null; // preset being edited, null = adding

  const $ = (id) => document.getElementById(id);
  const num = (v) => (v === null || v === undefined || v === "" ? "" : String(Number(v)));

  const FIELDS = [
    ["p-name", "name", "text"],
    ["p-brand", "brand", "text"],
    ["p-material", "material", "text"],
    ["p-net-weight", "net_weight_g", "num"],
    ["p-empty-spool", "spool_weight_g", "num"],
    ["p-nozzle-temp", "nozzle_temp", "int"],
    ["p-bed-temp", "bed_temp", "int"],
    ["p-density", "density_g_cm3", "num"],
    ["p-cfs-material", "cfs_material_code", "code"],
    ["p-cfs-vendor", "cfs_vendor_code", "code"],
    ["p-moisture", "moisture_rate", "numnull"],
  ];

  const ORCA = ["first_layer_nozzle", "first_layer_bed", "flow_ratio", "pressure_advance", "max_volumetric_speed",
    "cost_per_kg", "fan_min", "fan_max", "retraction_length", "retraction_speed"];
  let bases = [];

  function fillOrca(p) {
    const o = (p && p.orca) || {};
    const sel = $("o-inherits");
    sel.textContent = "";
    sel.append(SS.el("option", { value: "" }, "Automatic (from the material and finish)"));
    bases.forEach((b) => sel.append(SS.el("option", { value: b }, b)));
    if (o.inherits && !bases.includes(o.inherits)) sel.append(SS.el("option", { value: o.inherits }, o.inherits));
    sel.value = o.inherits || "";
    ORCA.forEach((k) => ($("o-" + k).value = o[k] === undefined || o[k] === null ? "" : String(o[k])));
  }

  function readOrca() {
    const o = {};
    if ($("o-inherits").value) o.inherits = $("o-inherits").value;
    ORCA.forEach((k) => {
      const v = $("o-" + k).value.trim();
      if (v !== "") o[k] = Number(v);
    });
    return o;
  }

  function render() {
    const q = $("preset-q").value.trim().toLowerCase();
    const usedOnly = $("preset-used").checked;
    const rows = presets.filter((p) => {
      if (usedOnly && !p.spool_count) return false;
      if (!q) return true;
      return [p.name, p.brand, p.material].join(" ").toLowerCase().includes(q);
    });
    const tbody = $("presets-tbody");
    tbody.textContent = "";
    if (!rows.length) {
      tbody.append(SS.el("tr", {}, SS.el("td", { colspan: "8", class: "empty-state" }, "No presets match")));
      return;
    }
    rows.forEach((p) => {
      const code = SS.el("td", {});
      const cfs = p.cfs || {};
      code.append(SS.el("div", { class: "mono" }, cfs.material_code || "–"));
      if (cfs.auto) {
        code.append(SS.el("div", { class: "meta", title: "Picked automatically from the material - the printer shows this Creality material" }, "Auto · " + (cfs.name || "")));
      } else {
        const sub = SS.el("div", { class: "meta" }, (cfs.name || "own code") + " ");
        sub.append(p.cfs_verified ? SS.el("span", { class: "badge ok" }, "Checked") : SS.el("span", { class: "badge warn", title: "Not checked on the printer yet" }, "Own"));
        code.append(sub);
      }

      const name = SS.el("td", {});
      name.append(SS.el("div", { class: "type-main" }, p.name || "Preset " + p.id),
        SS.el("div", { class: "meta" }, (p.brand || "") + (p.catalog_key ? " · in database" : "")));

      const del = SS.el("button", { class: "btn small danger", type: "button", onclick: () => remove(p) }, "Delete");
      if (p.spool_count) {
        del.disabled = true;
        del.title = p.spool_count + " spool(s) use this preset";
      }
      const actions = SS.el("div", { class: "btn-group" });
      actions.append(SS.el("button", { class: "btn small", type: "button", onclick: () => openDialog(p) }, "Edit"), del);

      tbody.append(SS.el("tr", {},
        SS.el("td", { class: "c-chip" }, SS.swatch({ colour_hex: p.colour_hex, finish: "" }, "md")),
        name,
        SS.el("td", {}, p.material || ""),
        SS.el("td", { class: "mono" }, [p.nozzle_temp, p.bed_temp].filter((v) => v !== null && v !== undefined).map((v) => v + "°").join(" / ") || "–"),
        SS.el("td", { class: "mono" }, num(p.net_weight_g) + " g", SS.el("div", { class: "meta" }, "spool " + num(p.spool_weight_g) + " g")),
        code,
        SS.el("td", { class: "mono" }, p.spool_count ? String(p.spool_count) : SS.el("span", { class: "meta" }, "0")),
        SS.el("td", { class: "actions" }, actions)
      ));
    });
  }

  async function load() {
    presets = await SS.api("/api/presets");
    presets.sort((a, b) => (b.spool_count || 0) - (a.spool_count || 0) || String(a.name).localeCompare(String(b.name)));
    const fill = (id, values) => {
      const list = $(id);
      list.textContent = "";
      [...new Set(values.filter(Boolean))].sort().forEach((v) => list.append(SS.el("option", { value: v })));
    };
    fill("brand-list", presets.map((p) => p.brand));
    fill("material-list", presets.map((p) => p.material));
    render();
  }

  let lookup = null;
  let catalogKey = "";

  function showLink() {
    $("preset-link").textContent = catalogKey
      ? "Linked to the database: " + catalogKey.split("|").filter(Boolean).join(" · ") + " - its colours show up when adding spools."
      : "Not linked to the database - search above to link it (then all its colours are listed when adding spools).";
  }

  function fillFromDatabase(r) {
    catalogKey = r.key;
    showLink();
    if (editing) return; // editing: just link, don't overwrite what's set
    const set = (id, v) => ($(id).value = v === null || v === undefined ? "" : String(v));
    set("p-name", r.name);
    set("p-brand", r.brand);
    set("p-material", r.material);
    set("p-net-weight", r.net_weight_g);
    set("p-empty-spool", r.spool_weight_g === null ? "" : Math.round(r.spool_weight_g));
    set("p-nozzle-temp", r.nozzle_temp);
    set("p-bed-temp", r.bed_temp);
    set("p-density", r.density);
    if (r.hexes && /^#[0-9A-F]{6}$/i.test(r.hexes[0] || "")) $("p-colour").value = r.hexes[0].toLowerCase();
  }

  async function catalogLine() {
    const line = $("catalog-line");
    try {
      const st = await SS.api("/api/catalog/status");
      line.textContent = "Filament database: " + st.count + " filaments from " + st.brands + " brands (SpoolmanDB" +
        (st.built ? ", " + st.built : "") + ") - used by the Look up boxes. ";
      const b = SS.el("button", { class: "btn small", type: "button" }, "Update it");
      b.addEventListener("click", async () => {
        b.disabled = true;
        b.textContent = "Updating…";
        try {
          await SS.api("/api/catalog/refresh", { method: "POST" });
          await catalogLine();
        } catch (err) {
          SS.showError(err.message);
          b.disabled = false;
          b.textContent = "Update it";
        }
      });
      line.append(b);
    } catch (err) {
      line.textContent = "";
    }
  }

  function openDialog(p, copyFrom) {
    editing = p || null;
    $("form-preset").reset();
    const src = p || copyFrom || null;
    $("preset-title").textContent = p ? "Edit " + (p.name || "preset") : "Add preset";
    FIELDS.forEach(([id, key]) => ($(id).value = src && src[key] !== null && src[key] !== undefined ? String(src[key]) : ""));
    $("p-colour").value = src && /^#[0-9a-f]{6}$/i.test(src.colour_hex || "") ? src.colour_hex.toLowerCase() : "#000000";
    $("p-verified").checked = !!(src && src.cfs_verified);
    fillOrca(src);
    $("p-cfs-material").placeholder = p && p.cfs && p.cfs.auto ? "Auto (" + p.cfs.material_code + ")" : "Auto";
    $("p-cfs-vendor").placeholder = p && p.cfs && p.cfs.auto ? "Auto (" + p.cfs.vendor_code + ")" : "Auto";
    $("cfs-auto-note").textContent = p && p.cfs
      ? (p.cfs.auto ? "Automatic: the printer will show " + p.cfs.name + " (" + p.cfs.material_code + "). " : "Own code: " + (p.cfs.name || p.cfs.material_code) + ". ") +
        "Leave both blank for automatic - fill them only to use one of Creality's own materials."
      : "Leave blank: SpoolSync picks the matching Creality material code from the type.";
    $("preset-delete").hidden = !p;
    $("preset-delete").disabled = !!(p && p.spool_count);
    $("preset-delete").title = p && p.spool_count ? p.spool_count + " spool(s) use this preset" : "";
    $("preset-save").textContent = p ? "Save" : "Add";
    if (!lookup) {
      lookup = SS.filamentLookup({ lines: true, onPick: fillFromDatabase, placeholder: "Search the filament database - e.g. sunlu matte petg" });
      $("preset-lookup").append(lookup);
    }
    lookup.reset();
    catalogKey = (p && p.catalog_key) || "";
    showLink();
    $("dlg-preset").showModal();
  }

  async function submit(event) {
    event.preventDefault();
    const body = { colour_hex: $("p-colour").value, cfs_verified: $("p-verified").checked, catalog_key: catalogKey,
      orca: readOrca() };
    FIELDS.forEach(([id, key, kind]) => {
      const raw = $(id).value.trim();
      if (kind === "text") body[key] = raw;
      else if (kind === "code") {
        if (raw || editing) body[key] = raw.toUpperCase();
      } else if (kind === "numnull") body[key] = raw === "" ? null : Number(raw);
      else if (raw !== "") body[key] = kind === "int" ? Math.round(Number(raw)) : Number(raw);
      else if (editing && (kind === "int")) body[key] = null;
    });
    let reset = [];
    if (editing && body.spool_weight_g !== undefined && Number(body.spool_weight_g) !== Number(editing.spool_weight_g)) {
      try {
        const own = (await SS.api("/api/presets/" + editing.id + "/overrides"))
          .filter((o) => Number(o.empty_spool_g) !== Number(body.spool_weight_g));
        if (own.length) {
          const choice = await askOverrides(own, body.spool_weight_g);
          if (choice === null) return;  // cancelled: nothing saved, the edit dialog stays open
          reset = choice;
        }
      } catch (err) {
        SS.showError(err.message);
        return;
      }
    }
    try {
      if (editing) await SS.api("/api/presets/" + editing.id, { method: "PATCH", body });
      if (editing && reset.length) {
        await SS.api("/api/presets/" + editing.id + "/reset-overrides", { method: "POST", body: { ids: reset } });
      }
      else await SS.api("/api/presets", { method: "POST", body });
      $("dlg-preset").close();
      SS.clearError();
      await load();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  // Spools with their own weighed empty-spool weight: ask which should take the preset's new
  // one. Resolves to the ids to overwrite ([] = none) or null when cancelled.
  function askOverrides(own, newWeight) {
    const dlg = $("dlg-overrides");
    const list = $("ov-list");
    list.textContent = "";
    $("ov-intro").textContent = (own.length === 1 ? "1 spool has its" : own.length + " spools have their") +
      " own empty-spool weight from weighing. Should " + (own.length === 1 ? "it" : "they") +
      " use the preset's new " + Math.round(newWeight) + " g instead?";
    const boxes = own.map((o) => {
      const box = SS.el("input", { type: "checkbox", checked: true });
      box.dataset.id = o.id;
      const row = SS.el("label", { class: "ov-row" }, box,
        SS.swatch({ colour_hex: o.colour_hex, colour_name: o.colour_name }, "sm"),
        SS.el("span", {}, "#" + o.id + " " + (o.colour_name || "") + (o.archived ? " (archived)" : "")),
        SS.el("span", { class: "meta mono" }, Math.round(o.empty_spool_g) + " g → " + Math.round(newWeight) + " g"));
      list.append(row);
      return box;
    });
    const toggle = $("ov-toggle");
    toggle.checked = true;
    toggle.indeterminate = false;
    const syncToggle = () => {
      const n = boxes.filter((b) => b.checked).length;
      toggle.checked = n === boxes.length;
      toggle.indeterminate = n > 0 && n < boxes.length;
      $("ov-selected").disabled = n === 0;
    };
    toggle.onchange = () => { boxes.forEach((b) => { b.checked = toggle.checked; }); syncToggle(); };
    boxes.forEach((b) => { b.onchange = syncToggle; });
    syncToggle();
    return new Promise((resolve) => {
      const done = (value) => { dlg.onclose = null; dlg.close(); resolve(value); };
      $("ov-all").onclick = () => done(own.map((o) => o.id));
      $("ov-selected").onclick = () => done(boxes.filter((b) => b.checked).map((b) => Number(b.dataset.id)));
      $("ov-none").onclick = () => done([]);
      $("ov-cancel").onclick = () => done(null);
      dlg.onclose = () => resolve(null);  // Esc
      dlg.showModal();
    });
  }

  async function remove(p) {
    if (!window.confirm("Delete the preset " + (p.name || "") + "?")) return;
    try {
      await SS.api("/api/presets/" + p.id, { method: "DELETE" });
      if ($("dlg-preset").open) $("dlg-preset").close();
      await load();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function handleImport(event) {
    const input = event.target;
    const file = input.files && input.files[0];
    if (!file) return;
    try {
      let data = JSON.parse(await file.text());
      if (!Array.isArray(data)) {
        if (data && Array.isArray(data.presets)) data = data.presets;
        else throw new Error("Import file must contain a JSON list of presets");
      }
      const out = await SS.api("/api/presets/import", { method: "POST", body: data });
      input.value = "";
      SS.showInfo("Imported " + ((out && out.imported) || 0) + " preset(s).");
      await load();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  function bind() {
    $("btn-add-preset").addEventListener("click", () => openDialog(null));
    $("preset-cancel").addEventListener("click", () => $("dlg-preset").close());
    $("preset-delete").addEventListener("click", () => editing && remove(editing));
    $("form-preset").addEventListener("submit", submit);
    $("import-file").addEventListener("change", handleImport);
    $("preset-q").addEventListener("input", render);
    $("preset-used").addEventListener("change", render);
  }

  async function init() {
    try {
      bind();
      bases = await SS.api("/api/orca/bases").catch(() => []);
      await load();
      catalogLine();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
