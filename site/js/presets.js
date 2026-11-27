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
    ["p-dry-hours", "dry_hours", "numnull"],
  ];

  const ORCA = ["first_layer_nozzle", "first_layer_bed", "flow_ratio", "pressure_advance", "max_volumetric_speed",
    "cost_per_kg", "fan_min", "fan_max", "retraction_length", "retraction_speed",
    "fan_off_first_layers", "overhang_fan", "z_hop"];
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
    $("o-notes").value = o.notes || "";
  }

  function readOrca() {
    const o = {};
    if ($("o-inherits").value) o.inherits = $("o-inherits").value;
    if ($("o-notes").value.trim()) o.notes = $("o-notes").value.trim();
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
    $("p-moisture").placeholder = src && src.moisture_rate_default
      ? "default " + src.moisture_rate_default + " (~" + Math.round(1 / src.moisture_rate_default) + " days open)" : "material default";
    $("p-dry-hours").placeholder = src && src.dry_hours_default ? "default " + src.dry_hours_default + " h" : "material default";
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
    loadColourTemps(p);
    $("dlg-preset").showModal();
  }

  // ---- settings per colour (temps + every Orca setting) -------------------------------------
  let colourTemps = [];  // [{colour_hex, colour_name, nozzle_temp, bed_temp, orca, spools, archived, inputs}]
  const ORCA_LABELS = {
    first_layer_nozzle: "First layer nozzle (°C)", first_layer_bed: "First layer bed (°C)",
    flow_ratio: "Flow ratio", pressure_advance: "Pressure advance",
    max_volumetric_speed: "Max volumetric speed (mm³/s)", cost_per_kg: "Cost per kg",
    fan_min: "Fan min (%)", fan_max: "Fan max (%)",
    retraction_length: "Retraction length (mm)", retraction_speed: "Retraction speed (mm/s)",
    fan_off_first_layers: "Fan off for first layers", overhang_fan: "Overhang & bridge fan (%)", z_hop: "Z-hop (mm)",
  };
  const ORCA_STEP = { flow_ratio: "0.001", pressure_advance: "0.001", max_volumetric_speed: "0.5",
    cost_per_kg: "0.01", retraction_length: "0.05", z_hop: "0.05" };

  // what the preset itself has for a key right now (the inputs above), for placeholders/prompts
  function presetValue(key) {
    const id = key === "nozzle_temp" ? "p-nozzle-temp" : key === "bed_temp" ? "p-bed-temp" : "o-" + key;
    return $(id).value.trim();
  }

  function refreshPlaceholders() {
    colourTemps.forEach((c) => {
      if (!c.inputs) return;
      Object.entries(c.inputs).forEach(([key, input]) => {
        input.placeholder = presetValue(key) || (key in ORCA_LABELS ? "Orca default" : "preset");
      });
      const own = Object.values(c.inputs).filter((i) => i.value !== "").length;
      c.badge.textContent = own ? own + " own" : "";
      c.badge.hidden = !own;
    });
  }

  async function loadColourTemps(p) {
    const box = $("colour-temps-box");
    const list = $("ct-list");
    list.textContent = "";
    colourTemps = [];
    box.hidden = !p;
    if (!p) return;
    try {
      colourTemps = await SS.api("/api/presets/" + p.id + "/colour-temps");
    } catch (err) {
      SS.showError(err.message);
      return;
    }
    if (!colourTemps.length) {
      list.append(SS.el("p", { class: "meta" }, "No spools of this preset yet - colours show up here once you add some."));
      return;
    }
    list.append(SS.el("div", { class: "ct-row ct-head" }, SS.el("span", {}), SS.el("span", {}, "Colour"),
      SS.el("span", {}, "Nozzle °C"), SS.el("span", {}, "Bed °C"), SS.el("span", {})));
    colourTemps.forEach((c) => {
      const input = (key, v, step) => {
        const i = SS.el("input", { type: "number", step: step || "1", min: "0" });
        if (v !== null && v !== undefined) i.value = String(v);
        i.addEventListener("input", refreshPlaceholders);
        return i;
      };
      c.inputs = { nozzle_temp: input("nozzle_temp", c.nozzle_temp), bed_temp: input("bed_temp", c.bed_temp) };
      const more = SS.el("div", { class: "ct-more form-grid" });
      Object.entries(ORCA_LABELS).forEach(([key, label]) => {
        c.inputs[key] = input(key, (c.orca || {})[key], ORCA_STEP[key]);
        more.append(SS.el("label", {}, label, c.inputs[key]));
      });
      more.hidden = true;
      c.badge = SS.el("span", { class: "badge" });
      const toggle = SS.el("button", { type: "button", class: "btn small" }, "More ▾");
      toggle.addEventListener("click", () => {
        more.hidden = !more.hidden;
        toggle.textContent = more.hidden ? "More ▾" : "Less ▴";
      });
      const count = c.spools ? c.spools + (c.spools === 1 ? " spool" : " spools") : (c.archived ? "archived only" : "no spools");
      list.append(SS.el("div", { class: "ct-row" },
        SS.swatch({ colour_hex: c.colour_hex, colour_name: c.colour_name }, "sm"),
        SS.el("span", {}, c.colour_name ? SS.cap(c.colour_name) : c.colour_hex, SS.el("span", { class: "meta" }, " · " + count), " ", c.badge),
        c.inputs.nozzle_temp, c.inputs.bed_temp, toggle), more);
    });
    // placeholders follow the preset's own values as they're edited
    ["p-nozzle-temp", "p-bed-temp", ...Object.keys(ORCA_LABELS).map((k) => "o-" + k)].forEach((id) => {
      $(id).oninput = refreshPlaceholders;
    });
    refreshPlaceholders();
  }

  function readColourTemps() {
    const val = (i) => (i.value === "" ? null : Number(i.value));
    return colourTemps.filter((c) => c.inputs).map((c) => {
      const orca = {};
      Object.keys(ORCA_LABELS).forEach((k) => { if (c.inputs[k].value !== "") orca[k] = Number(c.inputs[k].value); });
      return { colour_hex: c.colour_hex, colour_name: c.colour_name,
        nozzle_temp: val(c.inputs.nozzle_temp), bed_temp: val(c.inputs.bed_temp), orca };
    });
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
    const temps = readColourTemps();
    if (editing) {
      // colours with their own value for a setting the preset is changing
      const oldOrca = editing.orca || {};
      const newOrca = body.orca || {};
      const settings = [["nozzle_temp", "Nozzle", editing.nozzle_temp, body.nozzle_temp, " °C"],
        ["bed_temp", "Bed", editing.bed_temp, body.bed_temp, " °C"],
        ...Object.entries(ORCA_LABELS).map(([k, label]) => [k, label.replace(/ \(.*\)$/, ""), oldOrca[k], newOrca[k], ""])];
      const blank = (v) => v === null || v === undefined || v === "";
      const changed = settings.filter(([, , was, now]) => (blank(was) ? "" : Number(was)) !== (blank(now) ? "" : Number(now)));
      const own = (c, k) => (k === "nozzle_temp" || k === "bed_temp" ? c[k] : (c.orca || {})[k]);
      const affected = temps.map((c, i) => {
        const diffs = changed.filter(([k, , , now]) => !blank(own(c, k)) && (blank(now) || Number(own(c, k)) !== Number(now)));
        return diffs.length ? { id: i, c, diffs } : null;
      }).filter(Boolean);
      if (affected.length) {
        const choice = await askOverwrite({
          title: "Overwrite colours' own settings?",
          intro: (affected.length === 1 ? "1 colour has its" : affected.length + " colours have their") +
            " own value for a setting you changed. Should " + (affected.length === 1 ? "it" : "they") +
            " use the preset's new value instead?",
          items: affected.map((a) => ({
            id: a.id,
            swatch: { colour_hex: a.c.colour_hex, colour_name: a.c.colour_name },
            label: a.c.colour_name ? SS.cap(a.c.colour_name) : a.c.colour_hex,
            change: a.diffs.map(([k, name, , now, unit]) =>
              name + " " + own(a.c, k) + " → " + (blank(now) ? "default" : now + unit)).join(" · "),
          })),
        });
        if (choice === null) return;  // cancelled: nothing saved, the edit dialog stays open
        choice.forEach((i) => affected.find((a) => a.id === i).diffs.forEach(([k]) => {
          if (k === "nozzle_temp" || k === "bed_temp") temps[i][k] = null;
          else delete temps[i].orca[k];
        }));
      }
      if (body.spool_weight_g !== undefined && Number(body.spool_weight_g) !== Number(editing.spool_weight_g)) {
        try {
          const own = (await SS.api("/api/presets/" + editing.id + "/overrides"))
            .filter((o) => Number(o.empty_spool_g) !== Number(body.spool_weight_g));
          if (own.length) {
            const choice = await askOverwrite({
              title: "Overwrite spools' own weights?",
              intro: (own.length === 1 ? "1 spool has its" : own.length + " spools have their") +
                " own empty-spool weight from weighing. Should " + (own.length === 1 ? "it" : "they") +
                " use the preset's new " + Math.round(body.spool_weight_g) + " g instead?",
              items: own.map((o) => ({
                id: o.id,
                swatch: { colour_hex: o.colour_hex, colour_name: o.colour_name },
                label: "#" + o.id + " " + (o.colour_name || "") + (o.archived ? " (archived)" : ""),
                change: Math.round(o.empty_spool_g) + " g → " + Math.round(body.spool_weight_g) + " g",
              })),
            });
            if (choice === null) return;
            reset = choice;
          }
        } catch (err) {
          SS.showError(err.message);
          return;
        }
      }
    }
    try {
      if (editing) {
        await SS.api("/api/presets/" + editing.id, { method: "PATCH", body });
        if (colourTemps.length) {
          await SS.api("/api/presets/" + editing.id + "/colour-temps", { method: "PUT", body: temps });
        }
        if (reset.length) {
          await SS.api("/api/presets/" + editing.id + "/reset-overrides", { method: "POST", body: { ids: reset } });
        }
      } else {
        await SS.api("/api/presets", { method: "POST", body });
      }
      $("dlg-preset").close();
      SS.clearError();
      await load();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  // "Overwrite these?" with a ticked list. Resolves to the chosen ids ([] = none) or null
  // when cancelled. items: [{id, swatch, label, change}]
  function askOverwrite({ title, intro, items }) {
    const dlg = $("dlg-overrides");
    const list = $("ov-list");
    list.textContent = "";
    $("ov-title").textContent = title;
    $("ov-intro").textContent = intro;
    const boxes = items.map((it) => {
      const box = SS.el("input", { type: "checkbox", checked: true });
      box.dataset.id = it.id;
      list.append(SS.el("label", { class: "ov-row" }, box, SS.swatch(it.swatch, "sm"),
        SS.el("span", {}, it.label), SS.el("span", { class: "meta mono" }, it.change)));
      return box;
    });
    const toggle = $("ov-toggle");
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
      $("ov-all").onclick = () => done(items.map((it) => it.id));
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

  const norm = (v) => String(v || "").split(/\s+/).filter(Boolean).join(" ").toLowerCase();
  const presetKey = (p) => ["brand", "material", "name"].map((k) => norm(p[k])).join("|");
  const PRESET_LABELS = {
    nozzle_temp: "Nozzle", bed_temp: "Bed", net_weight_g: "Net weight", spool_weight_g: "Empty spool",
    density_g_cm3: "Density", diameter_mm: "Diameter", colour_hex: "Colour", catalog_key: "Database link",
    cfs_material_code: "CFS code", cfs_vendor_code: "CFS vendor", cfs_verified: "CFS checked", moisture_rate: "Moisture/day",
    dry_hours: "Hours to dry",
  };

  // human list of what importing `item` would change on preset `cur`
  function presetDiffs(cur, item) {
    const blank = (v) => v === null || v === undefined || v === "";
    const same = (a, b) => (blank(a) && blank(b)) || String(a).toLowerCase() === String(b).toLowerCase() ||
      (!isNaN(Number(a)) && !isNaN(Number(b)) && !blank(a) && !blank(b) && Number(a) === Number(b));
    const show = (v) => (blank(v) ? "–" : String(v));
    const out = [];
    Object.entries(PRESET_LABELS).forEach(([k, label]) => {
      if (k in item && !same(cur[k], item[k])) out.push(label + " " + show(cur[k]) + " → " + show(item[k]));
    });
    if ("orca" in item) {
      const a = cur.orca || {};
      const b = item.orca || {};
      [...new Set([...Object.keys(a), ...Object.keys(b)])].forEach((k) => {
        if (same(a[k], b[k])) return;
        if (k === "notes") out.push("Notes changed");
        else if (k === "inherits") out.push("Based on " + show(a[k]) + " → " + show(b[k]));
        else out.push((ORCA_LABELS[k] || k).replace(/ \(.*\)$/, "") + " " + show(a[k]) + " → " + show(b[k]));
      });
    }
    return out;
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
      // presets that would overwrite an existing one (same brand + material + name) and
      // actually change something: ask which to overwrite. New ones are always added.
      const clash = [];
      const fresh = [];
      data.forEach((item, i) => {
        const cur = presets.find((p) => presetKey(p) === presetKey(item));
        if (!cur) return fresh.push(item);
        const diffs = presetDiffs(cur, item);
        if (diffs.length) clash.push({ i, item, cur, diffs });
      });
      let chosen = [];
      if (clash.length) {
        const pick = await askOverwrite({
          title: "Overwrite existing presets?",
          intro: (clash.length === 1 ? "1 preset in the file matches" : clash.length + " presets in the file match") +
            " one you have and would change it. " + (fresh.length ? fresh.length + " new preset(s) get added either way." : ""),
          items: clash.map((c) => ({
            id: c.i,
            swatch: { colour_hex: c.cur.colour_hex, colour_name: c.cur.name },
            label: c.cur.name,
            change: c.diffs.slice(0, 3).join(" · ") + (c.diffs.length > 3 ? " · +" + (c.diffs.length - 3) + " more" : ""),
          })),
        });
        if (pick === null) { input.value = ""; return; }  // cancelled: nothing imported
        chosen = clash.filter((c) => pick.includes(c.i)).map((c) => c.item);
      }
      const send = [...fresh, ...chosen];
      input.value = "";
      if (!send.length) { SS.showInfo("Nothing imported."); return; }
      const out = await SS.api("/api/presets/import", { method: "POST", body: send });
      const skipped = (out && out.skipped) || [];
      SS.showInfo("Added " + ((out && out.imported) || 0) + ", updated " + ((out && out.updated) || 0) + " preset(s)." +
        (skipped.length ? " Skipped: " + skipped.join("; ") : ""));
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
