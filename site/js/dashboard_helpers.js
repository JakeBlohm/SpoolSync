// Pure logic + DOM helpers for the dashboard. Exposes window.DH.
(function () {
  function slotNumber(slot) {
    if (!slot) return NaN;
    const raw = slot.n !== undefined ? slot.n : slot.slot_no;
    return Number(raw);
  }

  function normalizeSlot(slot) {
    const n = slotNumber(slot);
    const spool = slot && slot.spool ? slot.spool : null;
    const present = slot
      ? slot.present !== false && (spool !== null || slot.needs_match === true)
      : false;
    return {
      n,
      label: slot && slot.label ? slot.label : null,
      present,
      spool,
      needs_match: !!(slot && slot.needs_match),
      colour_hex: slot && slot.colour_hex ? slot.colour_hex : "",
      suggestions: slot && Array.isArray(slot.suggestions) ? slot.suggestions : [],
    };
  }

  function collectSlotNumbers(slots) {
    const nums = new Set();
    if (Array.isArray(slots)) {
      slots.forEach((slot) => {
        const n = slotNumber(slot);
        if (!Number.isNaN(n)) nums.add(n);
      });
    } else if (slots && typeof slots === "object") {
      Object.keys(slots).forEach((key) => {
        const n = Number(key);
        if (!Number.isNaN(n)) nums.add(n);
      });
    }
    if (nums.size === 0) nums.add(0);
    if (!nums.has(0)) nums.add(0);
    return [...nums].sort((a, b) => (a === 0 ? 1 : 0) - (b === 0 ? 1 : 0) || a - b);
  }

  function remainingG(slot) {
    const spool = slot.spool || {};
    const value = spool.remaining_grams !== undefined ? spool.remaining_grams : spool.remaining_g;
    return value === null || value === undefined ? 0 : Number(value) || 0;
  }

  function isLow(slot) {
    const spool = slot.spool || {};
    if (spool.low === true) return true;
    const remaining = remainingG(slot);
    const threshold = spool.low_threshold_g;
    return threshold !== undefined && threshold !== null && remaining <= Number(threshold);
  }

  function neededItems(needed) {
    if (!needed) return [];
    if (Array.isArray(needed)) return needed;
    if (typeof needed === "object") {
      return Object.entries(needed).map(([key, value]) => {
        if (value && typeof value === "object") {
          const item = Object.assign({}, value);
          if (item.slot_no === undefined) item.slot_no = key;
          return item;
        }
        return { slot_no: key, needed_g: value };
      });
    }
    return [];
  }

  let _debounceTimer;
  function debounce(fn, ms) {
    clearTimeout(_debounceTimer);
    _debounceTimer = setTimeout(fn, ms);
  }

  function swatchColour(slot) {
    const spool = (slot && slot.spool) || {};
    return spool.colour_hex || (slot && slot.colour_hex) || "#ccc";
  }

  function spoolText(spool) {
    if (!spool) return "";
    if (spool.label) return spool.label;
    if (spool.name) return spool.name;
    const parts = [spool.brand, spool.material, spool.colour_name].filter(Boolean);
    return parts.length ? parts.join(" ") : "Spool " + spool.id;
  }

  function slotMetaText(label, n) {
    if (label !== undefined && label !== null && label !== "") return "Slot " + label;
    if (n === 0) return "Slot Side";
    if (n !== undefined && n !== null && n !== "") return "Slot " + n;
    return "Slot";
  }

  function topRow(slot, fallbackLabel) {
    const s = slot || {};
    const top = SS.el("div", { class: "slot-top" });
    top.style.display = "flex";
    top.style.alignItems = "center";
    top.style.gap = "8px";
    const label = s.label || fallbackLabel || (s.n === 0 ? "Side" : "");

    if (!s.present) {
      top.append(SS.el("span", { class: "meta" }, slotMetaText(label, s.n)));
      return top;
    }

    const swatch = SS.el("span", { class: "swatch" });
    swatch.style.display = "inline-block";
    swatch.style.width = "40px";
    swatch.style.height = "40px";
    swatch.style.borderRadius = "50%";
    swatch.style.border = "2px solid var(--border)";
    swatch.style.background = swatchColour(s);

    const boldText = s.needs_match
      ? "Unknown spool"
      : (s.spool && s.spool.label ? s.spool.label : "");
    const bold = SS.el("span", { class: "slot-label" }, boldText);
    bold.style.fontWeight = "bold";

    top.append(
      swatch,
      SS.el("span", { class: "meta" }, slotMetaText(label, s.n)),
      bold
    );
    return top;
  }

  function emptyCard(n, label) {
    const card = SS.el("div", { class: "card slot empty" });
    card.style.border = "1px dashed var(--border)";
    card.append(SS.el("div", { class: "meta" }, "Empty"));
    return card;
  }

  // Pick which spool is in a CFS slot. Best matches (same material, nearest colour - from the
  // server) come first and the best one is preselected; otherwise the user has to pick.
  function assignRow(n, spools, reload, suggestions) {
    const select = SS.el("select", {});
    select.style.flex = "1 1 140px";
    select.style.minWidth = "0"; // long spool names must not push the button out of the card
    const byId = new Map(spools.map((s) => [s.id, s]));
    const best = (suggestions || []).filter((id) => byId.has(id));
    if (spools.length) {
      if (!best.length) select.append(SS.el("option", { value: "" }, "Pick the spool…"));
      best.forEach((id) => select.append(SS.el("option", { value: String(id) }, "★ " + spoolText(byId.get(id)))));
      if (best.length) select.append(SS.el("option", { value: "", disabled: "disabled" }, "──────────"));
      spools.filter((s) => !best.includes(s.id)).forEach((spool) => {
        select.append(SS.el("option", { value: String(spool.id) }, spoolText(spool)));
      });
      select.value = best.length ? String(best[0]) : "";
    } else {
      select.append(SS.el("option", { value: "" }, "No spools"));
      select.disabled = true;
    }
    const button = SS.el("button", {
      class: "btn primary small",
      onclick: async () => {
        const value = select.value;
        if (!value) {
          SS.showError("Pick the spool that's in slot " + slotLabelOf(n) + " first.");
          return;
        }
        button.disabled = true;
        try {
          await SS.api("/api/slots/" + n, {
            method: "PUT",
            body: { spool_id: Number(value) },
          });
          if (reload) await reload();
        } catch (e) {
          SS.showError(e.message);
        } finally {
          button.disabled = false;
        }
      },
    }, "Set");
    if (!spools.length) button.disabled = true;
    const row = SS.el("div", { class: "slot-assign" });
    row.style.display = "flex";
    row.style.flexWrap = "wrap";
    row.style.alignItems = "center";
    row.style.gap = "8px";
    row.append(select, button);
    return row;
  }

  function slotLabelOf(n) {
    return n === 0 ? "Side" : Math.floor((n - 1) / 4) + 1 + "ABCD"[(n - 1) % 4];
  }

  function formatTemp(value) {
    if (value === null || value === undefined) return "—";
    return String(value) + "°C";
  }

  function isMotionLocked(status) {
    return !!(status && status.printing);
  }

  function cameraFrameSrc(printer) {
    const p = printer || {};
    if (p.camera_base && p.camera_stream) return "/camera.html";
    if (p.camera_url) return p.camera_url;
    return "";
  }

  const PRESET_TEMPS = Object.freeze({
    PLA: Object.freeze({ nozzle: 210, bed: 60 }),
    PETG: Object.freeze({ nozzle: 240, bed: 80 }),
  });

  window.DH = {
    slotNumber,
    normalizeSlot,
    collectSlotNumbers,
    remainingG,
    isLow,
    neededItems,
    debounce,
    swatchColour,
    spoolText,
    slotMetaText,
    topRow,
    emptyCard,
    assignRow,
    formatTemp,
    isMotionLocked,
    cameraFrameSrc,
    PRESET_TEMPS,
  };
})();
