(function () {
  const SS = window.SS;
  let spools = [];
  let allSpools = [];
  let presets = [];
  let stockKey = null;        // a stock group picked from "In stock"
  let editing = null;          // spool being edited
  let moving = null;
  let addPicker = null;
  let editPicker = null;
  let movePicker = null;
  let searchTimer = null;
  const selected = new Set();  // spool ids ticked for bulk actions
  let bulkMove = null;        // ids being moved together

  const $ = (id) => document.getElementById(id);

  function presetById(id) {
    return presets.find((p) => String(p.id) === String(id)) || null;
  }

  function safeColour(v, fallback) {
    return typeof v === "string" && /^#[0-9a-fA-F]{6}$/.test(v) ? v.toLowerCase() : fallback;
  }

  function typeText(s) {
    return [s.material, s.finish ? SS.cap(s.finish) : ""].filter(Boolean).join(" ");
  }

  function fullName(s) {
    return SS.spoolName(s);
  }

  function onPrinter(s) {
    const p = s.place || {};
    return !!p.feeding || p.kind === "printer" || p.kind === "cfs";
  }

  function stockGroupKey(s) {
    return [String(s.material || "").toUpperCase(), s.finish || "", SS.spoolColourName(s).toLowerCase()].join("|");
  }

  // ---- data ------------------------------------------------------------------------------
  async function loadPresets() {
    presets = await SS.api("/api/presets");
    const mats = [...new Set(presets.map((p) => p.material).filter(Boolean))].sort();
    const brands = [...new Set(presets.map((p) => p.brand).filter(Boolean))].sort();
    const matSel = $("filter-material");
    const brandSel = $("filter-brand");
    matSel.length = 1;
    brandSel.length = 1;
    mats.forEach((m) => matSel.append(SS.el("option", { value: m }, m)));
    brands.forEach((b) => brandSel.append(SS.el("option", { value: b }, b)));
    fillPresetSelect($("add-preset"));
    fillPresetSelect($("edit-preset"));

  }

  function fillPresetSelect(sel) {
    sel.textContent = "";
    const byMat = {};
    presets.forEach((p) => (byMat[p.material || "Other"] = byMat[p.material || "Other"] || []).push(p));
    Object.keys(byMat).sort().forEach((mat) => {
      const group = SS.el("optgroup", { label: mat });
      byMat[mat].sort((a, b) => (a.name || "").localeCompare(b.name || "")).forEach((p) =>
        group.append(SS.el("option", { value: String(p.id) }, p.name || "Preset " + p.id))
      );
      sel.append(group);
    });
  }

  async function loadSpools() {
    const params = new URLSearchParams();
    const q = $("filter-q").value.trim();
    if ($("filter-material").value) params.set("material", $("filter-material").value);
    if ($("filter-brand").value) params.set("brand", $("filter-brand").value);
    if ($("filter-low").checked) params.set("low", "1");
    const archived = $("filter-archived").checked;
    if (archived) params.set("archived", "1");
    const query = params.toString();
    const [list, all] = await Promise.all([
      SS.api("/api/spools" + (query ? "?" + query : "")),
      SS.api("/api/spools?archived=0"),
    ]);
    allSpools = all;
    spools = list.filter((s) => {
      if (stockKey && stockGroupKey(s) !== stockKey) return false;
      if (!q) return true;
      const hay = ["#" + s.id, fullName(s), s.preset_name, s.notes, s.place && s.place.label].join(" ").toLowerCase();
      return q.toLowerCase().split(/\s+/).every((w) => hay.includes(w));
    });
    SS.clearError();
    renderStock();
    renderTable();
    openSpoolFromHash();
  }

  function reload() {
    return loadSpools().catch((err) => SS.showError(err.message));
  }

  function openSpoolFromHash() {
    const m = /^#spool-(\d+)$/.exec(location.hash);
    if (!m) return;
    history.replaceState(null, "", location.pathname);
    const spool = allSpools.find((s) => Number(s.id) === Number(m[1])) || spools.find((s) => Number(s.id) === Number(m[1]));
    if (spool) openEdit(spool);
  }

  // ---- in stock summary ------------------------------------------------------------------
  function renderStock() {
    const groups = new Map();
    allSpools.forEach((s) => {
      const key = stockGroupKey(s);
      const g = groups.get(key) || { key, sample: s, grams: 0, count: 0 };
      g.grams += Number(s.remaining_g) || 0;
      g.count += 1;
      groups.set(key, g);
    });
    const list = $("stock-list");
    list.textContent = "";
    const sorted = [...groups.values()].sort((a, b) =>
      String(a.sample.material).localeCompare(String(b.sample.material)) || b.grams - a.grams
    );
    const bubbles = new Map();  // one rounded group per material
    const bubbleFor = (material) => {
      const name = material || "Other";
      if (!bubbles.has(name)) {
        const box = SS.el("div", { class: "stock-group" });
        const head = SS.el("div", { class: "sg-head" }, SS.el("span", { class: "sg-name" }, name));
        const items = SS.el("div", { class: "sg-items" });
        box.append(head, items);
        bubbles.set(name, { box, head, items, grams: 0, count: 0 });
      }
      return bubbles.get(name);
    };
    sorted.forEach((g) => {
      const s = g.sample;
      const bubble = bubbleFor(s.material);
      bubble.grams += g.grams;
      bubble.count += g.count;
      const item = SS.el("button", { type: "button", class: "stock-item" + (stockKey === g.key ? " on" : ""), title: "Show only these" });
      item.append(
        SS.swatch({ colour_hex: s.colour_hex, colour_name: SS.spoolColourName(s), finish: s.finish,
          colour_style: s.colour_style, colours: s.colours }, "md"),
        SS.el("span", { class: "si-name" }, typeText(s) + " " + SS.spoolColourName(s)),
        SS.el("span", { class: "si-amt" }, SS.kg(g.grams))
      );
      if (g.count > 1) item.append(SS.el("span", { class: "si-count" }, "×" + g.count));
      item.addEventListener("click", () => {
        stockKey = stockKey === g.key ? null : g.key;
        reload();
      });
      bubble.items.append(item);
    });
    [...bubbles.entries()]
      .sort(([a], [b]) => (a === "Other") - (b === "Other") || a.localeCompare(b, undefined, { numeric: true }))
      .forEach(([, b]) => {
        b.head.append(SS.el("span", { class: "meta" }, (b.count === 1 ? "1 spool" : b.count + " spools") + " · " + SS.kg(b.grams)));
        list.append(b.box);
      });
    if (!sorted.length) list.append(SS.el("span", { class: "meta" }, "Nothing in stock yet - add a spool."));
    const total = allSpools.reduce((a, s) => a + (Number(s.remaining_g) || 0), 0);
    $("stock-total").textContent = allSpools.length + " spools · " + SS.kg(total) + (stockKey ? " · showing one group (click it again to clear)" : "");
  }

  // ---- table -----------------------------------------------------------------------------
  function renderTable() {
    const tbody = $("spools-tbody");
    tbody.textContent = "";
    const shown = new Set(spools.map((s) => Number(s.id)));
    [...selected].forEach((id) => { if (!shown.has(id)) selected.delete(id); });
    updateBulkBar();
    if (!spools.length) {
      tbody.append(SS.el("tr", {}, SS.el("td", { colspan: "6", class: "empty-state" }, $("filter-archived").checked ? "No archived spools" : "No spools match")));
      return;
    }
    groupByMaterial(sortSpools(spools, $("sort-by").value)).forEach((g) => {
      tbody.append(groupRow(g));
      g.spools.forEach((s) => tbody.append(row(s)));
    });
    syncChecks();
  }

  // ---- sorting + material groups -----------------------------------------------------------
  const SORT_KEY = "spoolsync_spool_sort";
  const text = (v) => String(v || "").toLowerCase();
  const num = (v) => Number(v) || 0;
  const locationText = (s) => {
    const p = s.place || {};
    return p.label ? (p.kind === "cfs" ? "CFS " : "") + p.label : "~"; // unplaced last
  };
  const SORTS = {
    "remaining-desc": (a, b) => num(b.remaining_g) - num(a.remaining_g),
    "remaining-asc": (a, b) => num(a.remaining_g) - num(b.remaining_g),
    colour: (a, b) => text(SS.spoolColourName(a)).localeCompare(text(SS.spoolColourName(b))),
    brand: (a, b) => text(a.brand).localeCompare(text(b.brand)),
    location: (a, b) => locationText(a).localeCompare(locationText(b), undefined, { numeric: true }),
    moisture: (a, b) => num(b.moisture) - num(a.moisture),
    newest: (a, b) => num(b.id) - num(a.id),
    oldest: (a, b) => num(a.id) - num(b.id),
  };

  function sortSpools(list, how) {
    const cmp = SORTS[how] || SORTS["remaining-desc"];
    // ties fall back to roll number so the order never jumps between refreshes
    return [...list].sort((a, b) => cmp(a, b) || num(a.id) - num(b.id));
  }

  function groupByMaterial(list) {
    const groups = new Map();
    list.forEach((s) => {
      const name = s.material || "Other";
      if (!groups.has(name)) groups.set(name, { name, spools: [], grams: 0 });
      const g = groups.get(name);
      g.spools.push(s);
      g.grams += num(s.remaining_g);
    });
    return [...groups.values()].sort((a, b) =>
      (a.name === "Other") - (b.name === "Other") || a.name.localeCompare(b.name, undefined, { numeric: true }));
  }

  function groupRow(g) {
    const td = SS.el("td", { colspan: "6" });
    const ids = g.spools.map((s) => Number(s.id));
    const box = SS.el("input", { type: "checkbox", class: "sel-group", title: "Select all " + g.name, "aria-label": "Select all " + g.name });
    box.dataset.ids = ids.join(",");
    box.addEventListener("change", () => {
      ids.forEach((id) => (box.checked ? selected.add(id) : selected.delete(id)));
      syncChecks();
    });
    td.append(box,
      SS.el("span", { class: "group-name" }, g.name),
      SS.el("span", { class: "meta" }, g.spools.length + (g.spools.length === 1 ? " spool" : " spools") + " · " + SS.kg(g.grams))
    );
    return SS.el("tr", { class: "group-row" }, td);
  }

  function loadSortChoice() {
    try {
      const v = localStorage.getItem(SORT_KEY);
      if (v && SORTS[v]) $("sort-by").value = v;
    } catch (err) { /* storage unavailable - keep the default */ }
  }

  function saveSortChoice() {
    try { localStorage.setItem(SORT_KEY, $("sort-by").value); } catch (err) { /* ignore */ }
  }

  function row(s) {
    const tr = SS.el("tr", { class: s.archived ? "archived" : "" });
    const pct = Math.max(0, Math.min(100, Number(s.percent) || 0));
    const bar = SS.el("div", { class: s.low ? "bar low" : "bar" });
    const fill = SS.el("span", {});
    fill.style.width = pct + "%";
    bar.append(fill);
    bar.title = Math.round(pct) + "% of a full spool";

    const type = SS.el("td", {});
    const typeTop = SS.el("div", { class: "type-main" }, typeText(s) || s.preset_name);
    typeTop.append(" ", SS.el("span", { class: "roll-no", title: "Roll number (on its tag)" }, "#" + s.id));
    type.append(typeTop, SS.el("div", { class: "meta" }, SS.spoolColourName(s)));

    const rem = SS.el("td", { class: "rem" });
    const remTop = SS.el("div", { class: "mono" }, SS.grams(s.remaining_g));
    if (s.low && !s.archived) remTop.append(" ", SS.el("span", { class: "badge warn" }, "Low"));
    rem.append(remTop, bar);

    const loc = SS.el("td", {});
    const place = s.place || {};
    let label = (place.label || "Unplaced").replace(/ · feeding$/, "");
    if (place.kind === "cfs") label = "CFS " + label;
    const top = SS.el("div", { class: "loc-main" }, label);
    if (place.feeding) top.append(" ", SS.el("span", { class: "badge feeding" }, "Feeding"));
    loc.append(top);
    const moist = SS.el("div", { class: "meta" }, SS.moistureText(s) + (place.protection && place.protection !== "exposed" ? " · " + place.protection : "") +
      (s.dry_in_h ? " · dry in ~" + (s.dry_in_h < 1 ? Math.max(1, Math.round(s.dry_in_h * 60)) + " min" : Math.round(s.dry_in_h * 2) / 2 + " h") : ""));
    moist.title = s.moisture !== undefined ? "Moisture estimate: " + Math.round(s.moisture * 100) + "% of the needs-drying level" : "";
    loc.append(moist);

    const actions = SS.el("div", { class: "btn-group" });
    const b = (text, fn, cls) => SS.el("button", { class: "btn small" + (cls ? " " + cls : ""), type: "button", onclick: fn }, text);
    if (s.archived) {
      actions.append(b("Restore", () => restore(s), "primary"), b("Delete", () => remove(s), "danger"), b("Edit", () => openEdit(s)));
    } else {
      actions.append(
        onPrinter(s) ? b("Unload", () => unloadSpool(s)) : b("Load", () => loadSpool(s)),
        b("Move", () => openMove(s)),
        b("Clone", () => cloneSpool(s)),
        b("Edit", () => openEdit(s))
      );
      if (SS.app && SS.app.nfc) {
        const t = b(s.tag_uid ? "Tag ✓" : "Write tag", () => SS.app.writeTag(s.id), s.tag_uid ? "" : "primary");
        t.title = s.tag_uid ? "Tag linked (" + s.tag_uid + ") - tap to write the tags again" : "Write this spool's NFC tags";
        actions.append(t);
      }
    }

    const pick = SS.el("input", { type: "checkbox", class: "sel-one", "aria-label": "Select " + fullName(s) });
    pick.dataset.id = s.id;
    pick.checked = selected.has(Number(s.id));
    pick.addEventListener("change", () => {
      pick.checked ? selected.add(Number(s.id)) : selected.delete(Number(s.id));
      syncChecks();
    });
    if (selected.has(Number(s.id))) tr.classList.add("selected");
    tr.append(SS.el("td", { class: "c-chip" }, pick, SS.swatch(s, "lg")), type, SS.el("td", {}, s.brand || ""), rem, loc, SS.el("td", { class: "actions" }, actions));
    return tr;
  }

  // ---- actions ---------------------------------------------------------------------------
  async function run(fn) {
    try {
      await fn();
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  const loadSpool = (s) => run(() => SS.loadSpool(s.id));
  const unloadSpool = (s) => run(() => SS.api("/api/spools/" + s.id + "/unload", { method: "POST", body: { slot_id: null } }));
  const restore = (s) => run(() => SS.api("/api/spools/" + s.id, { method: "PATCH", body: { archived: 0 } }));

  function cloneSpool(s) {
    return run(async () => {
      const c = await SS.api("/api/spools/" + s.id + "/clone", { method: "POST" });
      SS.showInfo("Added another " + fullName(c) + " (full, unplaced) - use Move to put it somewhere.");
    });
  }

  async function remove(s) {
    if (!window.confirm("Delete " + fullName(s) + " for good?\nIts usage history goes too. This can't be undone.")) return false;
    await run(() => SS.api("/api/spools/" + s.id + "?permanent=1", { method: "DELETE" }));
    return true;
  }

  async function mountPicker(boxId, spool) {
    const box = $(boxId);
    box.textContent = "";
    const storage = (await SS.api("/api/storage")) || {};
    const picker = SS.placeSelect(storage, spool ? spool.place : null, spool ? spool.id : null);
    box.append(picker.element);
    return picker;
  }

  // ---- add -------------------------------------------------------------------------------
  let addColours = null;
  let editColours = null;

  function applyAddPreset(current) {
    const p = presetById($("add-preset").value);
    if (!p) return Promise.resolve();
    $("add-remaining").value = p.net_weight_g ? String(p.net_weight_g) : "";
    return addColours.load(p.id, current || null);
  }

  let addLookup = null;

  async function pickFromDatabase(row) {
    try {
      const out = await SS.api("/api/catalog/" + row.id + "/preset", { method: "POST" });
      if (out.created) {
        presets = await SS.api("/api/presets");
        fillPresetSelect($("add-preset"));
        fillPresetSelect($("edit-preset"));
      }
      $("add-preset").value = String(out.preset.id);
      await applyAddPreset({ hex: row.colour_hex, name: row.colour_name, finish: row.finish });
      $("add-remaining").value = String(row.net_weight_g || out.preset.net_weight_g || "");
      $("add-lookup-note").textContent = out.created
        ? "Filled in - new preset “" + out.preset.name + "” made from the database (check its CFS code on the Presets page)."
        : "Filled in from the database using your preset “" + out.preset.name + "”.";
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function openAdd() {
    $("form-add").reset();
    if (!addColours) {
      addColours = SS.colourChooser();
      $("add-colours").append(addColours);
    }
    if (!addLookup) {
      addLookup = SS.filamentLookup({ onPick: pickFromDatabase });
      $("add-lookup").append(addLookup);
    }
    addLookup.reset();
    $("add-lookup-note").textContent = "Or fill it in yourself:";
    $("add-qty").value = "1";
    const last = localStorage.getItem("spoolsync_last_preset");
    if (last && presetById(last)) $("add-preset").value = last;
    else {
      const counts = {};
      allSpools.forEach((s) => (counts[s.preset_id] = (counts[s.preset_id] || 0) + 1));
      const top = Object.entries(counts).sort((a, b) => b[1] - a[1])[0];
      if (top) $("add-preset").value = top[0];
    }
    await applyAddPreset();
    try {
      addPicker = await mountPicker("add-place", null);
    } catch (err) {
      SS.showError(err.message);
    }
    $("dlg-add").showModal();
    addLookup.querySelector("input").focus();
  }

  async function submitAdd(event) {
    event.preventDefault();
    const qty = Math.max(1, Math.min(50, Number($("add-qty").value) || 1));
    const remaining = $("add-remaining").value;
    const colour = addColours.value();
    if (!colour) {
      SS.showError("Pick a colour (or Not listed to add your own)");
      return;
    }
    const body = {
      preset_id: Number($("add-preset").value),
      colour_hex: colour.hex,
      colour_name: colour.name,
      finish: SS.FINISHES.includes(colour.finish) ? colour.finish : "",
      colour_style: colour.style || "",
      colour_hexes: colour.hexes || [],
      notes: $("add-notes").value.trim(),
    };
    if (remaining !== "") body.remaining_g = Number(remaining);
    localStorage.setItem("spoolsync_last_preset", String(body.preset_id));
    const place = addPicker ? addPicker.value() : {};
    $("add-submit").disabled = true;
    try {
      let unplaced = 0;
      let lastCreated = null;
      for (let i = 0; i < qty; i += 1) {
        const created = await SS.api("/api/spools", { method: "POST", body });
        lastCreated = created;
        if (place.slot_id || place.group_id || place.cfs_slot) {
          // one spool per slot; a slotless group (shelf) takes them all
          if (i === 0 || place.group_id) {
            await SS.api("/api/spools/" + created.id + "/move", { method: "POST", body: place });
          } else unplaced += 1;
        }
      }
      await addColours.commit();
      $("dlg-add").close();
      // In the phone app, go straight to writing the new spool's tags (Close skips it).
      if (SS.app && SS.app.nfc && qty === 1 && lastCreated) SS.app.writeTag(lastCreated.id);
      if (unplaced) SS.showInfo(`Added ${qty}. A slot holds one spool, so ${unplaced} ${unplaced === 1 ? "is" : "are"} unplaced - use Move.`);
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    } finally {
      $("add-submit").disabled = false;
    }
  }

  // ---- edit (with weigh) -------------------------------------------------------------
  async function openEdit(s) {
    editing = s;
    $("edit-title").textContent = fullName(s);
    $("edit-number").textContent = "#" + s.id;
    $("edit-preset").value = String(s.preset_id);
    if (!editColours) {
      editColours = SS.colourChooser();
      $("edit-colours").append(editColours);
    }
    await editColours.load(s.preset_id, { hex: safeColour(s.colour_hex, "#000000"), name: s.colour_name, finish: s.finish,
      style: s.colour_style, hexes: s.colours });
    $("edit-notes").value = s.notes || "";
    $("edit-low").value = s.low_threshold_g === null || s.low_threshold_g === undefined ? "" : String(Math.round(s.low_threshold_g));
    $("edit-now").textContent = SS.grams(s.remaining_g) + " left";
    $("edit-now-bar").style.width = Math.max(0, Math.min(100, Number(s.percent) || 0)) + "%";
    $("weigh-gross").value = "";
    $("weigh-filament-only").checked = false;
    $("weigh-empty").value = s.empty_spool_g !== undefined ? String(s.empty_spool_g) : "";
    $("weigh-empty-note").textContent = s.empty_spool_custom
      ? "Empty spool weight set for this spool."
      : "From the " + (s.preset_name || "preset") + " preset - change it if your empty spool weighs differently.";
    $("edit-archive").textContent = s.archived ? "Restore" : "Archive";
    $("edit-tag").textContent = s.tag_uid ? "NFC tag linked (" + s.tag_uid + ")" : "No NFC tag yet";
    $("edit-write-tag").hidden = !(SS.app && SS.app.nfc);
    $("edit-write-tag").textContent = s.tag_uid ? "Write tags again" : "Write NFC tags";
    updateWeighPreview();
    try {
      editPicker = await mountPicker("edit-place", s);
    } catch (err) {
      SS.showError(err.message);
    }
    $("dlg-edit").showModal();
  }

  function updateWeighPreview() {
    const filamentOnly = $("weigh-filament-only").checked;
    $("weigh-empty-label").hidden = filamentOnly;
    $("weigh-empty-note").hidden = filamentOnly;
    const raw = $("weigh-gross").value;
    const gross = Number(raw);
    const empty = Number($("weigh-empty").value) || 0;
    const out = $("weigh-result");
    if (raw === "" || !Number.isFinite(gross)) {
      out.textContent = "";
      return;
    }
    const net = filamentOnly ? gross : Math.max(0, gross - empty);
    out.textContent = filamentOnly
      ? "→ " + Math.round(net) + " g filament left"
      : Math.round(gross) + " − " + Math.round(empty) + " g spool = " + Math.round(net) + " g filament left";
  }

  async function submitEdit(event) {
    event.preventDefault();
    const s = editing;
    try {
      const colour = editColours.value();
      if (!colour) throw new Error("Pick a colour (or Not listed to add your own)");
      const body = { notes: $("edit-notes").value.trim() };
      if (colour.hex.toLowerCase() !== String(s.colour_hex || "").toLowerCase() || colour.name !== (s.colour_name || "")) {
        body.colour_hex = colour.hex;
        body.colour_name = colour.name;
      }
      if (colour.finish !== s.finish && SS.FINISHES.includes(colour.finish)) body.finish = colour.finish;
      const curHexes = (s.colour_style ? s.colours : []).join(",").toUpperCase();
      if ((colour.style || "") !== (s.colour_style || "") || (colour.hexes || []).join(",").toUpperCase() !== curHexes) {
        body.colour_style = colour.style || "";
        body.colour_hexes = colour.hexes || [];
        body.colour_hex = colour.hex;
      }
      if (String(s.preset_id) !== $("edit-preset").value) body.preset_id = Number($("edit-preset").value);
      if ($("edit-low").value !== "") body.low_threshold_g = Number($("edit-low").value);
      await SS.api("/api/spools/" + s.id, { method: "PATCH", body });
      const raw = $("weigh-gross").value;
      if (raw !== "") {
        const filamentOnly = $("weigh-filament-only").checked;
        const w = { gross_g: Number(raw), filament_only: filamentOnly };
        const empty = $("weigh-empty").value;
        if (!filamentOnly && empty !== "" && Number(empty) !== Number(s.empty_spool_g)) w.empty_spool_g = Number(empty);
        await SS.api("/api/spools/" + s.id + "/weigh", { method: "POST", body: w });
      }
      if (editPicker && editPicker.changed()) {
        await SS.api("/api/spools/" + s.id + "/move", { method: "POST", body: editPicker.value() });
      }
      await editColours.commit();
      $("dlg-edit").close();
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function archiveFromEdit() {
    const s = editing;
    $("dlg-edit").close();
    if (s.archived) return restore(s);
    if (!window.confirm("Archive " + fullName(s) + "? (You can restore it from the Archived filter.)")) return;
    await run(() => SS.api("/api/spools/" + s.id, { method: "DELETE" }));
  }

  async function deleteFromEdit() {
    $("dlg-edit").close();
    const done = await remove(editing);
    if (!done) $("dlg-edit").showModal();
  }

  // ---- move ------------------------------------------------------------------------------
  async function openMove(s) {
    moving = s;
    bulkMove = null;
    $("move-bulk-note").hidden = true;
    $("move-what").textContent = fullName(s);
    try {
      movePicker = await mountPicker("move-place", s);
      $("move-dialog").showModal();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function openBulkMove() {
    bulkMove = [...selected];
    moving = null;
    $("move-what").textContent = bulkMove.length + (bulkMove.length === 1 ? " spool" : " spools");
    $("move-bulk-note").hidden = false;
    try {
      movePicker = await mountPicker("move-place", null);
      $("move-dialog").showModal();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function submitMove() {
    if (bulkMove && movePicker) {
      try {
        const r = await SS.api("/api/spools/bulk", { method: "POST", body: Object.assign({ ids: bulkMove, action: "move" }, movePicker.value()) });
        $("move-dialog").close();
        selected.clear();
        await loadSpools();
        SS.showInfo("Moved " + r.done.length + (r.done.length === 1 ? " spool." : " spools."));
      } catch (err) {
        SS.showError(err.message);
      }
      return;
    }
    if (!moving || !movePicker) return;
    try {
      if (movePicker.changed()) {
        await SS.api("/api/spools/" + moving.id + "/move", { method: "POST", body: movePicker.value() });
      }
      $("move-dialog").close();
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  // ---- multi-select ------------------------------------------------------------------------
  function syncChecks() {
    document.querySelectorAll("#spools-tbody .sel-one").forEach((b) => {
      b.checked = selected.has(Number(b.dataset.id));
      b.closest("tr").classList.toggle("selected", b.checked);
    });
    document.querySelectorAll("#spools-tbody .sel-group").forEach((b) => {
      const ids = b.dataset.ids.split(",").map(Number);
      const n = ids.filter((id) => selected.has(id)).length;
      b.checked = n === ids.length;
      b.indeterminate = n > 0 && n < ids.length;
    });
    updateBulkBar();
  }

  function updateBulkBar() {
    const n = selected.size;
    const all = $("sel-all");
    all.checked = n > 0 && n === spools.length;
    all.indeterminate = n > 0 && n < spools.length;
    $("bulk-bar").hidden = n === 0;
    $("bulk-count").textContent = n + " selected";
    const archived = $("filter-archived").checked;
    $("bulk-move").hidden = archived;
    $("bulk-archive").hidden = archived;
    $("bulk-restore").hidden = !archived;
  }

  function selectedSpools() {
    return spools.filter((s) => selected.has(Number(s.id)));
  }

  function listNames(list) {
    const names = list.slice(0, 8).map(fullName);
    if (list.length > 8) names.push("… and " + (list.length - 8) + " more");
    return names.join("\n");
  }

  async function bulkAction(action) {
    const list = selectedSpools();
    if (!list.length) return;
    const count = list.length + (list.length === 1 ? " spool" : " spools");
    const question = action === "delete"
      ? "Delete " + count + " for good?\nTheir usage history goes too. This can't be undone.\n\n" + listNames(list)
      : "Archive " + count + "? (You can restore them from the Archived filter.)\n\n" + listNames(list);
    if (!window.confirm(question)) return;
    let message = "";
    await run(async () => {
      const r = await SS.api("/api/spools/bulk", { method: "POST", body: { ids: list.map((s) => s.id), action } });
      selected.clear();
      const failed = Object.entries(r.errors || {});
      const verb = action === "delete" ? "Deleted " : "Archived ";
      message = verb + r.done.length + (r.done.length === 1 ? " spool" : " spools") +
        (failed.length ? ". Not done: " + failed.map(([id, why]) => "#" + id + " (" + why + ")").join(", ") : ".");
    });
    if (message) SS.showInfo(message);
  }

  async function bulkRestore() {
    const list = selectedSpools();
    let ok = false;
    await run(async () => {
      for (const s of list) await SS.api("/api/spools/" + s.id, { method: "PATCH", body: { archived: 0 } });
      selected.clear();
      ok = true;
    });
    if (ok) SS.showInfo("Restored " + list.length + (list.length === 1 ? " spool." : " spools."));
  }

  // ---- wiring ----------------------------------------------------------------------------
  function bindEvents() {
    $("filter-q").addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(reload, 200);
    });
    ["filter-material", "filter-brand", "filter-low", "filter-archived"].forEach((id) => $(id).addEventListener("change", reload));
    $("sel-all").addEventListener("change", () => {
      if ($("sel-all").checked) spools.forEach((s) => selected.add(Number(s.id)));
      else selected.clear();
      syncChecks();
    });
    $("bulk-move").addEventListener("click", openBulkMove);
    $("bulk-archive").addEventListener("click", () => bulkAction("archive"));
    $("bulk-delete").addEventListener("click", () => bulkAction("delete"));
    $("bulk-restore").addEventListener("click", bulkRestore);
    $("bulk-clear").addEventListener("click", () => { selected.clear(); syncChecks(); });
    $("filter-archived").addEventListener("change", () => selected.clear());
    $("sort-by").addEventListener("change", () => {
      saveSortChoice();
      renderTable();
    });
    $("btn-add-spool").addEventListener("click", openAdd);
    $("add-cancel").addEventListener("click", () => $("dlg-add").close());
    $("edit-cancel").addEventListener("click", () => $("dlg-edit").close());
    $("edit-archive").addEventListener("click", archiveFromEdit);
    $("edit-delete").addEventListener("click", deleteFromEdit);
    $("move-confirm").addEventListener("click", submitMove);
    $("move-cancel").addEventListener("click", () => $("move-dialog").close());
    $("form-add").addEventListener("submit", submitAdd);
    $("form-edit").addEventListener("submit", submitEdit);
    $("add-preset").addEventListener("change", () => applyAddPreset());
    $("edit-preset").addEventListener("change", () => {
      const s = editing;
      editColours.load(Number($("edit-preset").value), s ? { hex: s.colour_hex, name: s.colour_name, finish: s.finish,
        style: s.colour_style, hexes: s.colours } : null);
    });
    ["weigh-gross", "weigh-empty", "weigh-filament-only"].forEach((id) => {
      $(id).addEventListener("input", updateWeighPreview);
      $(id).addEventListener("change", updateWeighPreview);
    });
    window.addEventListener("hashchange", openSpoolFromHash);
    $("edit-write-tag").addEventListener("click", () => { if (editing && SS.app) SS.app.writeTag(editing.id); });
    // the phone app wrote a spool's tags: show the new tag state
    window.addEventListener("spoolsync-tag-written", () => {
      if ($("dlg-edit").open) $("dlg-edit").close();
      reload();
    });
  }

  async function init() {
    try {
      loadSortChoice();
      bindEvents();
      await loadPresets();
      await loadSpools();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
