(function () {
  const SS = window.SS;
  let storage = { groups: [], standalone: [] };
  let unplaced = [];
  let allSpools = [];
  let cfsSlots = []; // the printer's CFS slots (1A-4D), from /api/slots
  let current = null; // spool open in the tile dialog
  let editing = null; // {kind: "group"|"slot", item}

  function $(id) {
    return document.getElementById(id);
  }

  function safeColour(value, fallback) {
    return typeof value === "string" && /^#[0-9a-fA-F]{6}$/.test(value) ? value.toLowerCase() : fallback;
  }

  function spoolLabel(spool) {
    if (!spool) return "";
    return SS.spoolName(spool);
  }

  function rollNo(spool) {
    return SS.el("span", { class: "roll-no", title: "Roll number (on its tag)" }, "#" + spool.id);
  }

  function actionRow(...buttons) {
    const row = SS.el("div", { class: "control-row" });
    buttons.forEach((button) => row.append(button));
    return row;
  }

  function rulesText(item) {
    if (!item.print_from) return "";
    let text = "Prints from here";
    text += item.materials && item.materials.length ? " · " + item.materials.join(", ") : " · any material";
    if (item.required_for && item.required_for.length) text += " · required for " + item.required_for.join(", ");
    return text;
  }

  // opts.cfs = the CFS slot (from /api/slots): drops / drags / clicks act on that slot
  function slotTile(slot, opts = {}) {
    const tile = SS.el("div", { class: "card slot-tile" });
    const cfs = opts.cfs || null;
    if (cfs) tile.dataset.drop = "cfs:" + cfs.slot_no;
    else if (slot.id != null) tile.dataset.drop = "slot:" + slot.id;
    if (slot.spool) draggable(tile, slot.spool, cfs ? cfs.slot_no : null);
    tile.style.minWidth = "0";
    tile.style.border = slot.spool ? "1px solid var(--border)" : "1px dashed var(--border)";
    tile.style.padding = "10px";
    tile.style.display = "flex";
    tile.style.flexDirection = "column";
    tile.style.gap = "6px";

    const top = SS.el("div", {});
    top.style.display = "flex";
    top.style.alignItems = "center";
    top.style.gap = "8px";
    top.append(SS.el("span", { class: "meta" }, slot.label || slot.name || "Slot"));
    tile.append(top);

    if (slot.spool) {
      const line = SS.el("div", { class: "spool-line" });
      line.append(SS.swatch(slot.spool, "md"), SS.el("div", { class: "sl-name slot-label" }, spoolLabel(slot.spool)), rollNo(slot.spool));
      tile.append(line);
      const info = SS.el("div", {});
      info.style.display = "flex";
      info.style.alignItems = "center";
      info.style.gap = "8px";
      info.style.flexWrap = "wrap";
      info.append(SS.el("span", {}, SS.grams(slot.spool.remaining_g)), SS.moistureBadge(slot.spool));
      if (slot.feeding) info.append(SS.el("span", { class: "badge badge-feeding" }, "feeding"));
      tile.append(info);
    } else {
      tile.append(SS.el("div", { class: "meta" }, cfs && cfs.present ? "Unknown spool - tap to pick it" : "Empty"));
    }
    if (cfs) {
      tile.style.cursor = "pointer";
      tile.addEventListener("click", () => openCfsDialog(cfs));
    } else if (slot.spool) {
      tile.style.cursor = "pointer";
      tile.addEventListener("click", () => openTileDialog(slot.spool));
    }
    return tile;
  }

  function groupCard(group) {
    const card = SS.el("section", { class: "card" });
    card.append(SS.el("h2", {}, group.name || "Group"));
    const meta = "Protection: " + (group.protection || "exposed") + (group.slotless ? " · no slots" : "");
    card.append(SS.el("div", { class: "meta" }, meta));
    const rules = rulesText(group);
    if (rules) card.append(SS.el("div", { class: "meta rules" }, rules));

    const groups = storage.groups || [];
    const index = groups.findIndex((g) => g.id === group.id);
    const up = SS.el("button", { class: "btn", type: "button", title: "Move up", onclick: () => moveGroup(index, -1) }, "↑");
    const down = SS.el("button", { class: "btn", type: "button", title: "Move down", onclick: () => moveGroup(index, 1) }, "↓");
    up.disabled = index <= 0;
    down.disabled = index >= groups.length - 1;
    const buttons = [up, down, SS.el("button", { class: "btn", type: "button", onclick: () => openEdit("group", group) }, "Edit")];
    if (!group.slotless) {
      buttons.push(SS.el("button", { class: "btn", type: "button", onclick: () => addGroupSlot(group) }, "Add slot"));
    }
    card.append(actionRow(...buttons));

    if (group.slotless) card.dataset.drop = "group:" + group.id;
    const grid = SS.el("div", { class: "slot-grid" });
    (group.slots || []).forEach((slot) => grid.append(slotTile(slot)));
    if (group.slotless && !(group.slots || []).length) grid.append(SS.el("div", { class: "meta" }, "Empty"));
    card.append(grid);
    return card;
  }

  async function moveGroup(index, step) {
    const ids = (storage.groups || []).map((g) => g.id);
    const target = index + step;
    if (index < 0 || target < 0 || target >= ids.length) return;
    [ids[index], ids[target]] = [ids[target], ids[index]];
    try {
      storage = await SS.api("/api/storage/groups/order", { method: "POST", body: { ids } });
      render();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  function standaloneCard() {
    const card = SS.el("section", { class: "card" });
    card.append(SS.el("h2", {}, "Standalone"));
    const slots = storage.standalone || [];
    if (!slots.length) {
      card.append(SS.el("div", { class: "meta" }, "No slots"));
      return card;
    }
    const grid = SS.el("div", { class: "slot-grid" });
    slots.forEach((slot) => {
      const tile = slotTile(slot);
      const rules = rulesText(slot);
      if (rules) tile.append(SS.el("div", { class: "meta rules" }, rules));
      tile.append(
        actionRow(
          SS.el("button", {
            class: "btn",
            type: "button",
            onclick: (event) => {
              event.stopPropagation();
              openEdit("slot", slot);
            },
          }, "Edit")
        )
      );
      grid.append(tile);
    });
    card.append(grid);
    return card;
  }

  function unplacedCard() {
    const card = SS.el("section", { class: "card" });
    card.dataset.drop = "none";
    card.append(SS.el("h2", {}, "Unplaced"));
    if (!unplaced.length) {
      card.append(SS.el("div", { class: "meta" }, "No unplaced spools"));
      return card;
    }
    unplaced.forEach((spool) => {
      const row = SS.el("div", {});
      row.style.display = "flex";
      row.style.alignItems = "center";
      row.style.justifyContent = "space-between";
      row.style.gap = "10px";
      row.style.padding = "8px 0";
      row.style.borderBottom = "1px solid var(--border)";
      const info = SS.el("div", {});
      info.style.display = "flex";
      info.style.alignItems = "center";
      info.style.gap = "8px";
      info.style.flexWrap = "wrap";
      info.append(
        SS.swatch(spool, "sm"),
        SS.el("span", {}, spoolLabel(spool)),
        rollNo(spool),
        SS.el("span", { class: "meta" }, SS.grams(spool.remaining_g)),
        SS.moistureBadge(spool)
      );
      if (spool.place && spool.place.feeding) info.append(SS.el("span", { class: "badge badge-feeding" }, "feeding"));
      row.append(info, SS.el("button", { class: "btn", type: "button", onclick: () => openTileDialog(spool) }, "Move"));
      draggable(row, spool, null);
      card.append(row);
    });
    return card;
  }

  // ---- CFS: its own storage area, made from the slots the printer reports ------------------
  // Looks like any other storage tile; clicking it picks / changes / removes its spool.
  function cfsTile(slot) {
    const full = slot.spool ? allSpools.find((sp) => sp.id === slot.spool.id) || slot.spool : null;
    return slotTile({ label: "CFS · " + slot.label, spool: full }, { cfs: slot });
  }

  let cfsEditing = null;

  function openCfsDialog(slot) {
    cfsEditing = slot;
    $("cfs-title").textContent = "CFS slot " + slot.label;
    $("cfs-now").textContent = slot.spool ? "Now: " + spoolLabel(slot.spool) + " #" + slot.spool.id
      : (slot.present ? "The printer sees a spool here - which one is it?" : "Empty");
    const select = $("cfs-select");
    while (select.firstChild) select.removeChild(select.firstChild);
    const best = (slot.suggestions || []).filter((id) => allSpools.some((sp) => sp.id === id));
    select.append(SS.el("option", { value: "" }, slot.spool ? "Change to…" : "Pick the spool…"));
    best.forEach((id) => {
      const sp = allSpools.find((x) => x.id === id);
      select.append(SS.el("option", { value: String(id) }, "★ " + spoolLabel(sp) + " #" + sp.id));
    });
    allSpools.filter((sp) => !best.includes(sp.id) && !(slot.spool && sp.id === slot.spool.id)).forEach((sp) => {
      select.append(SS.el("option", { value: String(sp.id) }, spoolLabel(sp) + " #" + sp.id));
    });
    if (best.length && !slot.spool) select.value = String(best[0]);
    $("cfs-remove").hidden = !slot.spool;
    $("cfs-dialog").showModal();
  }

  function submitCfs(event) {
    event.preventDefault();
    const slot = cfsEditing;
    const value = $("cfs-select").value;
    if (!slot) return;
    if (!value) return SS.showError("Pick the spool that's in slot " + slot.label + " first.");
    $("cfs-dialog").close();
    run(() => SS.api("/api/slots/" + slot.slot_no, { method: "PUT", body: { spool_id: Number(value) } }));
  }

  function removeCfs() {
    const slot = cfsEditing;
    $("cfs-dialog").close();
    if (slot) run(() => SS.api("/api/slots/" + slot.slot_no, { method: "PUT", body: { spool_id: null } }));
  }

  function cfsCard() {
    const card = SS.el("section", { class: "card" });
    card.append(SS.el("h2", {}, "CFS"));
    if (!cfsSlots.length) {
      card.append(SS.el("div", { class: "meta" }, "No CFS seen yet - it shows up here once the printer reports its slots."));
      return card;
    }
    card.append(SS.el("div", { class: "meta" }, "Protection: sealed"));
    card.append(SS.el("div", { class: "meta rules" }, "Prints from here · slots come from the printer"));
    const grid = SS.el("div", { class: "slot-grid" });
    cfsSlots.forEach((slot) => grid.append(cfsTile(slot)));
    card.append(grid);
    return card;
  }

  // ---- drag a spool onto another place (mouse: drag; touch: hold, then drag) ---------------
  // Sources: a storage tile with a spool, a CFS tile with a spool, an Unplaced row.
  // Targets (data-drop): "slot:<id>" storage slot (swaps if taken), "group:<id>" slotless
  // group, "cfs:<n>" CFS slot, "none" the Unplaced card.
  let drag = null;
  let suppressClick = false;

  function draggable(el, spool, cfsSlot) {
    el.classList.add("spool-drag");
    el.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || event.target.closest("button, select, input, a")) return;
      const d = { spool, cfsSlot, el, x: event.clientX, y: event.clientY, id: event.pointerId,
        touch: event.pointerType !== "mouse", active: false, ghost: null, over: null, timer: null };
      if (d.touch) d.timer = setTimeout(() => startDrag(d), 350);
      drag = d;
    });
  }

  function startDrag(d) {
    if (drag !== d || d.active) return;
    d.active = true;
    const ghost = SS.el("div", { class: "drag-ghost" });
    ghost.append(SS.swatch(d.spool, "sm"), SS.el("span", {}, spoolLabel(d.spool) + " #" + d.spool.id));
    document.body.append(ghost);
    d.ghost = ghost;
    d.el.classList.add("dragging");
    document.body.classList.add("is-dragging");
    moveGhost(d, d.x, d.y);
    if (navigator.vibrate && d.touch) navigator.vibrate(15);
  }

  function moveGhost(d, x, y) {
    d.ghost.style.left = x + 12 + "px";
    d.ghost.style.top = y + 12 + "px";
    const under = document.elementFromPoint(x, y);
    const target = under && under.closest("[data-drop]");
    if (target !== d.over) {
      if (d.over) d.over.classList.remove("drop-over");
      d.over = target && target !== d.el ? target : null;
      if (d.over) d.over.classList.add("drop-over");
    }
  }

  function endDrag(cancel) {
    const d = drag;
    drag = null;
    if (!d) return;
    clearTimeout(d.timer);
    if (!d.active) return;
    suppressClick = true;
    setTimeout(() => { suppressClick = false; }, 0);
    d.ghost.remove();
    d.el.classList.remove("dragging");
    document.body.classList.remove("is-dragging");
    if (d.over) d.over.classList.remove("drop-over");
    if (!cancel && d.over) dropSpool(d.spool, d.cfsSlot, d.over.dataset.drop);
  }

  document.addEventListener("pointermove", (event) => {
    const d = drag;
    if (!d || event.pointerId !== d.id) return;
    const far = Math.hypot(event.clientX - d.x, event.clientY - d.y) > 8;
    if (!d.active) {
      if (!far) return;
      if (d.touch) { endDrag(true); return; } // moved before the hold: it's a scroll
      startDrag(d);
    }
    event.preventDefault();
    moveGhost(d, event.clientX, event.clientY);
  }, { passive: false });
  // touch: once the hold started a drag, keep the page from scrolling and follow the finger
  // (also covers browsers that stop sending pointer events when a touch moves)
  document.addEventListener("touchmove", (event) => {
    if (!drag || !drag.active) return;
    event.preventDefault();
    const t = event.touches[0];
    if (t) moveGhost(drag, t.clientX, t.clientY);
  }, { passive: false });
  document.addEventListener("touchend", () => { if (drag && drag.active) endDrag(false); });
  document.addEventListener("pointerup", () => endDrag(false));
  document.addEventListener("pointercancel", () => endDrag(true));
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") endDrag(true); });
  document.addEventListener("click", (event) => {
    if (suppressClick) { event.stopPropagation(); event.preventDefault(); }
  }, true);
  document.addEventListener("contextmenu", (event) => { if (drag && drag.active) event.preventDefault(); });

  function cfsSpoolAt(slotNo) {
    const slot = cfsSlots.find((sl) => sl.slot_no === slotNo);
    return slot && slot.spool ? slot.spool.id : null;
  }

  function dropSpool(spool, fromCfs, where) {
    const [kind, raw] = String(where || "").split(":");
    const id = Number(raw);
    const putSlot = (n, spoolId) => SS.api("/api/slots/" + n, { method: "PUT", body: { spool_id: spoolId } });
    const move = (body) => SS.api("/api/spools/" + spool.id + "/move", { method: "POST", body });
    if (kind === "cfs") {
      if (fromCfs === id) return;
      const other = cfsSpoolAt(id);
      run(async () => {
        await putSlot(id, spool.id);
        if (fromCfs && other && other !== spool.id) await putSlot(fromCfs, other); // swap two CFS slots
      });
    } else if (kind === "slot") {
      run(() => move({ slot_id: id }));
    } else if (kind === "group") {
      run(() => move({ group_id: id }));
    } else if (kind === "none") {
      run(() => (fromCfs ? putSlot(fromCfs, null) : move({ slot_id: null })));
    }
  }

  function render() {
    const root = $("app");
    while (root.firstChild) root.removeChild(root.firstChild);
    root.append(cfsCard());
    const groups = storage.groups || [];
    if (!groups.length) {
      root.append(SS.el("section", { class: "card" }, SS.el("div", { class: "meta" }, "No groups")));
    } else {
      groups.forEach((group) => root.append(groupCard(group)));
    }
    root.append(standaloneCard());
    root.append(unplacedCard());
  }

  async function reload() {
    SS.clearError();
    const [storageData, spools, slots] = await Promise.all([
      SS.api("/api/storage"), SS.api("/api/spools"), SS.api("/api/slots").catch(() => []),
    ]);
    storage = storageData || { groups: [], standalone: [] };
    allSpools = (Array.isArray(spools) ? spools : []).filter((sp) => sp && !sp.archived);
    cfsSlots = (Array.isArray(slots) ? slots : []).filter((sl) => sl.slot_no >= 1 && sl.slot_no <= 16);
    unplaced = (Array.isArray(spools) ? spools : []).filter(
      (spool) => spool && spool.place && (spool.place.kind === "none" || spool.place.kind === "printer") && !spool.archived
    );
    render();
  }

  // ---- tile dialog: move / load / unplace / dried
  let picker = null;

  function openTileDialog(spool) {
    if (!spool) return;
    current = spool;
    $("tile-title").textContent = spoolLabel(spool) + " #" + spool.id;
    $("tile-place").textContent = "Now: " + (spool.place ? spool.place.label : "Unplaced");
    $("tile-unload").hidden = !(spool.place && spool.place.feeding);
    const box = $("move-place");
    while (box.firstChild) box.removeChild(box.firstChild);
    picker = SS.placeSelect(storage, spool.place, spool.id);
    box.append(picker.element);
    $("tile-dialog").showModal();
  }

  async function run(fn) {
    try {
      await fn();
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  function submitMove(event) {
    event.preventDefault();
    if (!picker) return;
    const body = picker.value();
    $("tile-dialog").close();
    if (!picker.changed()) return;
    run(() => SS.api("/api/spools/" + current.id + "/move", { method: "POST", body }));
  }

  function loadCurrent() {
    $("tile-dialog").close();
    run(() => SS.loadSpool(current.id));
  }

  function unloadCurrent() {
    $("tile-dialog").close();
    run(() => SS.api("/api/spools/" + current.id + "/unload", { method: "POST", body: {} }));
  }

  function markDried() {
    $("tile-dialog").close();
    run(() => SS.api("/api/spools/" + current.id + "/dried", { method: "POST" }));
  }

  // ---- edit dialog for groups and standalone slots
  function setRules(prefix, item) {
    $(prefix + "-print-from").checked = Boolean(item && item.print_from);
    $(prefix + "-materials").value = item && item.materials ? item.materials.join(", ") : "";
    $(prefix + "-required").value = item && item.required_for ? item.required_for.join(", ") : "";
    $(prefix + "-rules").hidden = !$(prefix + "-print-from").checked;
  }

  function readRules(prefix) {
    return {
      print_from: $(prefix + "-print-from").checked,
      materials: $(prefix + "-materials").value.trim(),
      required_for: $(prefix + "-required").value.trim(),
    };
  }

  function openEdit(kind, item) {
    editing = { kind, item };
    $("edit-title").textContent = "Edit " + (item.name || (kind === "group" ? "group" : "slot"));
    $("edit-name").value = item.name || "";
    $("edit-protection").value = item.protection || "exposed";
    $("edit-print-box").hidden = kind === "group" && item.slotless;
    setRules("edit", item);
    $("edit-dialog").showModal();
  }

  function submitEdit(event) {
    event.preventDefault();
    if (!editing) return;
    const body = Object.assign(
      { name: $("edit-name").value.trim(), protection: $("edit-protection").value },
      editing.kind === "group" && editing.item.slotless ? {} : readRules("edit")
    );
    const url = editing.kind === "group" ? "/api/storage/groups/" : "/api/storage/slots/";
    $("edit-dialog").close();
    run(() => SS.api(url + editing.item.id, { method: "PATCH", body }));
  }

  function deleteEditing() {
    if (!editing) return;
    const name = editing.item.name || editing.item.id;
    if (!window.confirm("Delete " + name + "? It has to be empty.")) return;
    const url = editing.kind === "group" ? "/api/storage/groups/" : "/api/storage/slots/";
    $("edit-dialog").close();
    run(() => SS.api(url + editing.item.id, { method: "DELETE" }));
  }

  function addGroupSlot(group) {
    run(() => SS.api("/api/storage/groups/" + group.id + "/slots", { method: "POST" }));
  }

  function submitGroup(event) {
    event.preventDefault();
    const slotless = $("group-slotless").checked;
    const body = Object.assign(
      {
        name: $("group-name").value.trim(),
        slots: slotless ? 0 : Number($("group-slots").value),
        protection: $("group-protection").value,
        slotless,
      },
      slotless ? {} : readRules("group")
    );
    run(async () => {
      await SS.api("/api/storage/groups", { method: "POST", body });
      $("group-form").reset();
      syncFormVisibility();
    });
  }

  function submitStandalone(event) {
    event.preventDefault();
    const body = Object.assign(
      { name: $("standalone-name").value.trim(), protection: $("standalone-protection").value },
      readRules("standalone")
    );
    run(async () => {
      await SS.api("/api/storage/slots", { method: "POST", body });
      $("standalone-form").reset();
      syncFormVisibility();
    });
  }

  function syncFormVisibility() {
    const slotless = $("group-slotless").checked;
    $("group-slots-label").hidden = slotless;
    $("group-print-box").hidden = slotless;
    ["group", "standalone", "edit"].forEach((p) => {
      $(p + "-rules").hidden = !$(p + "-print-from").checked;
    });
  }

  function bindEvents() {
    $("group-form").addEventListener("submit", submitGroup);
    $("standalone-form").addEventListener("submit", submitStandalone);
    $("tile-form").addEventListener("submit", submitMove);
    $("tile-load").addEventListener("click", loadCurrent);
    $("tile-unload").addEventListener("click", unloadCurrent);
    $("tile-dried").addEventListener("click", markDried);
    $("tile-close").addEventListener("click", () => $("tile-dialog").close());
    $("cfs-form").addEventListener("submit", submitCfs);
    $("cfs-remove").addEventListener("click", removeCfs);
    $("cfs-close").addEventListener("click", () => $("cfs-dialog").close());
    $("edit-form").addEventListener("submit", submitEdit);
    $("edit-delete").addEventListener("click", deleteEditing);
    $("edit-close").addEventListener("click", () => $("edit-dialog").close());
    ["group-slotless", "group-print-from", "standalone-print-from", "edit-print-from"].forEach((id) =>
      $(id).addEventListener("change", syncFormVisibility)
    );
    syncFormVisibility();
  }

  async function init() {
    try {
      bindEvents();
      await reload();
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
