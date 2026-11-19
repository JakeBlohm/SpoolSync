(function () {
  const SS = window.SS;
  let storage = { groups: [], standalone: [] };
  let unplaced = [];
  let currentSpoolId = null;

  function $(id) {
    return document.getElementById(id);
  }

  function safeColour(value, fallback) {
    return typeof value === "string" && /^#[0-9a-fA-F]{6}$/.test(value) ? value.toLowerCase() : fallback;
  }

  function spoolLabel(spool) {
    if (!spool) return "";
    if (spool.label) return spool.label;
    if (spool.name) return spool.name;
    if (spool.colour_name) return spool.colour_name;
    return "Spool " + spool.id;
  }

  function moistureBadge(spool) {
    const status = spool && spool.moisture_status ? spool.moisture_status : "";
    if (!status) {
      return SS.el("span", { class: "badge muted", title: "Estimate" }, "no data");
    }
    let cls = "badge muted";
    if (status === "dry") cls = "badge";
    else if (status === "needs drying") cls = "badge warn";
    return SS.el("span", { class: cls, title: "Estimate" }, status);
  }

  function actionRow(...buttons) {
    const row = SS.el("div", {});
    row.style.display = "flex";
    row.style.flexWrap = "wrap";
    row.style.gap = "6px";
    buttons.forEach((button) => row.append(button));
    return row;
  }

  function allSlots() {
    const slots = [];
    (storage.groups || []).forEach((group) => {
      (group.slots || []).forEach((slot) => slots.push(slot));
    });
    (storage.standalone || []).forEach((slot) => slots.push(slot));
    return slots;
  }

  function slotTile(slot, onClick) {
    const tile = SS.el("div", { class: "card slot-tile" });
    tile.style.border = "1px solid var(--border)";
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

    const name = slot.label || slot.name || "Slot";
    top.append(dot, SS.el("span", { class: "meta" }, name));
    tile.append(top);

    if (slot.spool) {
      dot.style.background = safeColour(slot.spool.colour_hex, "#ccc");
      tile.append(SS.el("div", { class: "slot-label" }, spoolLabel(slot.spool)));

      const info = SS.el("div", {});
      info.style.display = "flex";
      info.style.alignItems = "center";
      info.style.gap = "8px";
      info.style.flexWrap = "wrap";
      info.append(SS.el("span", {}, SS.grams(slot.spool.remaining_g)), moistureBadge(slot.spool));
      tile.append(info);

      if (onClick) {
        tile.style.cursor = "pointer";
        tile.addEventListener("click", onClick);
      }
    } else {
      dot.style.background = "transparent";
      dot.style.border = "1px solid var(--border)";
      tile.style.border = "1px dashed var(--border)";
      tile.append(SS.el("div", { class: "meta" }, "Empty"));
    }

    return tile;
  }

  function groupCard(group) {
    const card = SS.el("section", { class: "card" });
    card.append(SS.el("h2", {}, group.name || "Group"));
    card.append(SS.el("div", { class: "meta" }, "Protection: " + (group.protection || "exposed")));

    const actions = actionRow(
      SS.el("button", { class: "btn", type: "button", onclick: () => renameGroup(group) }, "Rename"),
      SS.el("button", { class: "btn", type: "button", onclick: () => changeGroupProtection(group) }, "Protection"),
      SS.el("button", { class: "btn", type: "button", onclick: () => addGroupSlot(group) }, "Add slot"),
      SS.el("button", { class: "btn", type: "button", onclick: () => deleteGroup(group) }, "Delete")
    );
    card.append(actions);

    const grid = SS.el("div", { class: "slot-grid" });
    (group.slots || []).forEach((slot) => {
      grid.append(slotTile(slot, () => openTileDialog(slot.spool)));
    });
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
      const tile = slotTile(slot, () => openTileDialog(slot.spool));
      if (!slot.spool) {
        tile.append(
          actionRow(
            SS.el("button", { class: "btn", type: "button", onclick: (event) => { event.stopPropagation(); renameSlot(slot); } }, "Rename"),
            SS.el("button", { class: "btn", type: "button", onclick: (event) => { event.stopPropagation(); changeSlotProtection(slot); } }, "Protection"),
            SS.el("button", { class: "btn", type: "button", onclick: (event) => { event.stopPropagation(); deleteSlot(slot); } }, "Delete")
          )
        );
      }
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
        moistureBadge(spool)
      );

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
    const [storageData, spools] = await Promise.all([
      SS.api("/api/storage"),
      SS.api("/api/spools"),
    ]);
    storage = storageData || { groups: [], standalone: [] };
    unplaced = (Array.isArray(spools) ? spools : []).filter(
      (spool) => spool && spool.place && spool.place.kind === "none" && !spool.archived
    );
    render();
  }

  function openTileDialog(spool) {
    if (!spool) return;
    currentSpoolId = spool.id;
    const select = $("move-select");
    while (select.firstChild) select.removeChild(select.firstChild);

    const slots = allSlots();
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

    $("tile-dialog").showModal();
  }

  async function submitMove(event) {
    event.preventDefault();
    try {
      const slotId = Number($("move-select").value);
      if (!Number.isFinite(slotId)) throw new Error("Choose a destination slot");
      await SS.api("/api/spools/" + currentSpoolId + "/move", {
        method: "POST",
        body: { slot_id: slotId },
      });
      $("tile-dialog").close();
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function loadSpool() {
    try {
      await SS.api("/api/spools/" + currentSpoolId + "/load", { method: "POST" });
      $("tile-dialog").close();
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function unplaceSpool() {
    try {
      await SS.api("/api/spools/" + currentSpoolId + "/unload", {
        method: "POST",
        body: { slot_id: null },
      });
      $("tile-dialog").close();
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function markDried() {
    try {
      await SS.api("/api/spools/" + currentSpoolId + "/dried", { method: "POST" });
      $("tile-dialog").close();
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function renameGroup(group) {
    const name = window.prompt("Group name", group.name || "");
    if (name === null) return;
    const trimmed = name.trim();
    if (!trimmed) return;
    try {
      await SS.api("/api/storage/groups/" + group.id, {
        method: "PATCH",
        body: { name: trimmed },
      });
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function changeGroupProtection(group) {
    const protection = window.prompt(
      "Protection (drying, sealed, container, exposed)",
      group.protection || "exposed"
    );
    if (protection === null) return;
    const value = protection.trim();
    if (!value) return;
    try {
      await SS.api("/api/storage/groups/" + group.id, {
        method: "PATCH",
        body: { protection: value },
      });
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function addGroupSlot(group) {
    try {
      await SS.api("/api/storage/groups/" + group.id + "/slots", { method: "POST" });
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function deleteGroup(group) {
    if (!window.confirm("Delete group " + (group.name || group.id) + "?")) return;
    try {
      await SS.api("/api/storage/groups/" + group.id, { method: "DELETE" });
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function renameSlot(slot) {
    const name = window.prompt("Slot name", slot.name || "");
    if (name === null) return;
    const trimmed = name.trim();
    if (!trimmed) return;
    try {
      await SS.api("/api/storage/slots/" + slot.id, {
        method: "PATCH",
        body: { name: trimmed },
      });
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function changeSlotProtection(slot) {
    const protection = window.prompt(
      "Protection (drying, sealed, container, exposed)",
      slot.protection || "exposed"
    );
    if (protection === null) return;
    const value = protection.trim();
    if (!value) return;
    try {
      await SS.api("/api/storage/slots/" + slot.id, {
        method: "PATCH",
        body: { protection: value },
      });
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function deleteSlot(slot) {
    if (!window.confirm("Delete slot " + (slot.name || slot.id) + "?")) return;
    try {
      await SS.api("/api/storage/slots/" + slot.id, { method: "DELETE" });
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function submitGroup(event) {
    event.preventDefault();
    try {
      await SS.api("/api/storage/groups", {
        method: "POST",
        body: {
          name: $("group-name").value.trim(),
          slots: Number($("group-slots").value),
          protection: $("group-protection").value,
        },
      });
      $("group-form").reset();
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function submitStandalone(event) {
    event.preventDefault();
    try {
      await SS.api("/api/storage/slots", {
        method: "POST",
        body: {
          name: $("standalone-name").value.trim(),
          protection: $("standalone-protection").value,
        },
      });
      $("standalone-form").reset();
      await reload();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  function bindEvents() {
    $("group-form").addEventListener("submit", submitGroup);
    $("standalone-form").addEventListener("submit", submitStandalone);
    $("tile-form").addEventListener("submit", submitMove);
    $("tile-load").addEventListener("click", loadSpool);
    $("tile-unplace").addEventListener("click", unplaceSpool);
    $("tile-dried").addEventListener("click", markDried);
    $("tile-close").addEventListener("click", () => $("tile-dialog").close());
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
