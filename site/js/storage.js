(function () {
  const SS = window.SS;
  let storage = { groups: [], standalone: [] };
  let unplaced = [];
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
    return spool.label || spool.name || spool.colour_name || "Spool " + spool.id;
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

  function slotTile(slot) {
    const tile = SS.el("div", { class: "card slot-tile" });
    tile.style.border = slot.spool ? "1px solid var(--border)" : "1px dashed var(--border)";
    tile.style.padding = "10px";
    tile.style.display = "flex";
    tile.style.flexDirection = "column";
    tile.style.gap = "6px";

    const top = SS.el("div", {});
    top.style.display = "flex";
    top.style.alignItems = "center";
    top.style.gap = "8px";
    const dot = SS.el("span", {});
    dot.style.width = "12px";
    dot.style.height = "12px";
    dot.style.borderRadius = "50%";
    dot.style.flex = "0 0 auto";
    top.append(dot, SS.el("span", { class: "meta" }, slot.label || slot.name || "Slot"));
    tile.append(top);

    if (slot.spool) {
      dot.style.background = safeColour(slot.spool.colour_hex, "#ccc");
      tile.append(SS.el("div", { class: "slot-label" }, spoolLabel(slot.spool)));
      const info = SS.el("div", {});
      info.style.display = "flex";
      info.style.alignItems = "center";
      info.style.gap = "8px";
      info.style.flexWrap = "wrap";
      info.append(SS.el("span", {}, SS.grams(slot.spool.remaining_g)), SS.moistureBadge(slot.spool));
      if (slot.feeding) info.append(SS.el("span", { class: "badge badge-feeding" }, "feeding"));
      tile.append(info);
      tile.style.cursor = "pointer";
      tile.addEventListener("click", () => openTileDialog(slot.spool));
    } else {
      dot.style.border = "1px solid var(--border)";
      tile.append(SS.el("div", { class: "meta" }, "Empty"));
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

    const buttons = [SS.el("button", { class: "btn", type: "button", onclick: () => openEdit("group", group) }, "Edit")];
    if (!group.slotless) {
      buttons.push(SS.el("button", { class: "btn", type: "button", onclick: () => addGroupSlot(group) }, "Add slot"));
    }
    card.append(actionRow(...buttons));

    const grid = SS.el("div", { class: "slot-grid" });
    (group.slots || []).forEach((slot) => grid.append(slotTile(slot)));
    if (group.slotless && !(group.slots || []).length) grid.append(SS.el("div", { class: "meta" }, "Empty"));
    card.append(grid);
    return card;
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
        SS.el("span", {}, spoolLabel(spool)),
        SS.el("span", { class: "meta" }, SS.grams(spool.remaining_g)),
        SS.moistureBadge(spool)
      );
      if (spool.place && spool.place.feeding) info.append(SS.el("span", { class: "badge badge-feeding" }, "feeding"));
      row.append(info, SS.el("button", { class: "btn", type: "button", onclick: () => openTileDialog(spool) }, "Move"));
      card.append(row);
    });
    return card;
  }

  function render() {
    const root = $("app");
    while (root.firstChild) root.removeChild(root.firstChild);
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
    const [storageData, spools] = await Promise.all([SS.api("/api/storage"), SS.api("/api/spools")]);
    storage = storageData || { groups: [], standalone: [] };
    unplaced = (Array.isArray(spools) ? spools : []).filter(
      (spool) => spool && spool.place && (spool.place.kind === "none" || spool.place.kind === "printer") && !spool.archived
    );
    render();
  }

  // ---- tile dialog: move / load / unplace / dried
  function openTileDialog(spool) {
    if (!spool) return;
    current = spool;
    $("tile-title").textContent = spoolLabel(spool);
    $("tile-place").textContent = spool.place ? spool.place.label : "";
    $("tile-unload").hidden = !(spool.place && spool.place.feeding);

    const select = $("move-select");
    while (select.firstChild) select.removeChild(select.firstChild);
    (storage.groups || []).forEach((group) => {
      if (group.slotless) {
        select.append(SS.el("option", { value: "g:" + group.id }, group.name + " (no slots)"));
        return;
      }
      (group.slots || []).forEach((slot) => {
        let text = slot.label || slot.name;
        if (slot.spool && slot.spool.id !== spool.id) text += " (swap with " + spoolLabel(slot.spool) + ")";
        select.append(SS.el("option", { value: "s:" + slot.id }, text));
      });
    });
    (storage.standalone || []).forEach((slot) => {
      let text = slot.label || slot.name;
      if (slot.spool && slot.spool.id !== spool.id) text += " (swap with " + spoolLabel(slot.spool) + ")";
      select.append(SS.el("option", { value: "s:" + slot.id }, text));
    });
    if (!select.firstChild) {
      const option = SS.el("option", { value: "" }, "No storage yet");
      option.disabled = true;
      select.append(option);
    }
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
    const value = $("move-select").value || "";
    const id = Number(value.slice(2));
    if (!id) return SS.showError("Choose where to move it");
    const body = value.startsWith("g:") ? { slot_id: null, group_id: id } : { slot_id: id };
    $("tile-dialog").close();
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

  function unplaceCurrent() {
    $("tile-dialog").close();
    run(() => SS.api("/api/spools/" + current.id + "/move", { method: "POST", body: { slot_id: null } }));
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
    $("tile-unplace").addEventListener("click", unplaceCurrent);
    $("tile-dried").addEventListener("click", markDried);
    $("tile-close").addEventListener("click", () => $("tile-dialog").close());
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
