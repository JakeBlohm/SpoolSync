(function () {
  let pollTimer = null;
  let ws = null;

  const {
    normalizeSlot,
    collectSlotNumbers,
    spoolText,
    remainingG,
    isLow,
    topRow,
    emptyCard,
    assignRow,
    neededItems,
    debounce,
    formatTemp,
    isMotionLocked,
    cameraFrameSrc,
    PRESET_TEMPS,
  } = DH;

  let controlPollTimer = null;
  let controlStatus = null;
  let controlPollInFlight = false;

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function controlLocked(status) {
    const s = status || {};
    return isMotionLocked(s) || s.state === "printing" || s.state === "paused";
  }

  function heaterTemp(status, key) {
    const s = status || {};
    if (s[key] !== undefined && s[key] !== null) return s[key];
    const heater = s[key === "nozzle_temp" ? "extruder" : "bed"];
    if (heater && heater.temp !== undefined && heater.temp !== null) return heater.temp;
    return null;
  }

  function heaterTarget(status, key) {
    const s = status || {};
    if (s[key] !== undefined && s[key] !== null) return s[key];
    const heater = s[key === "nozzle_target" ? "extruder" : "bed"];
    if (heater && heater.target !== undefined && heater.target !== null) return heater.target;
    return 0;
  }

  function renderControlCard(status) {
    const s = status || {};
    if (!s.online) {
      return "<h3>Control</h3><p>Printer offline</p>";
    }

    const locked = controlLocked(s);
    const motionBtnClass = "btn" + (locked ? " disabled" : "");
    const macroSource = s.macros || [];
    const macroNames = (Array.isArray(macroSource) ? macroSource : Object.keys(macroSource))
      .map((macro) => (typeof macro === "string" ? macro : macro && macro.name))
      .filter(Boolean);
    const macroButtons = macroNames
      .map(
        (name) =>
          `<button type="button" class="${motionBtnClass}" data-macro="${escapeHtml(name)}">${escapeHtml(name)}</button>`
      )
      .join("");

    return [
      "<h3>Control</h3>",
      `<div class="control-row temps">Nozzle: ${formatTemp(heaterTemp(s, "nozzle_temp"))} / Bed: ${formatTemp(heaterTemp(s, "bed_temp"))}</div>`,
      '<form class="control-form temp-form" autocomplete="off">',
      '<label class="meta" for="nozzle-target">Nozzle target</label>',
      `<input id="nozzle-target" class="temp-input" type="number" inputmode="numeric" min="0" max="300" step="1" value="${Number(heaterTarget(s, "nozzle_target")) || 0}" />`,
      '<label class="meta" for="bed-target">Bed target</label>',
      `<input id="bed-target" class="temp-input" type="number" inputmode="numeric" min="0" max="100" step="1" value="${Number(heaterTarget(s, "bed_target")) || 0}" />`,
      "</form>",
      '<div class="control-row presets">',
      '<button type="button" class="btn" data-preset="PLA">PLA</button>',
      '<button type="button" class="btn" data-preset="PETG">PETG</button>',
      '<button type="button" class="btn" data-preset="Off">Off</button>',
      "</div>",
      '<div class="control-row home">',
      `<button type="button" class="${motionBtnClass}" data-home="all">Home All</button>`,
      `<button type="button" class="${motionBtnClass}" data-home="xy">XY</button>`,
      `<button type="button" class="${motionBtnClass}" data-home="z">Z</button>`,
      "</div>",
      '<div class="jog-pad">',
      '<select id="jog-step" class="jog-step">',
      '<option value="0.1">0.1</option>',
      '<option value="1" selected>1</option>',
      '<option value="10">10</option>',
      '<option value="50">50</option>',
      "</select>",
      '<div class="jog-grid">',
      `<button type="button" class="${motionBtnClass}" data-jog="x-">X-</button>`,
      `<button type="button" class="${motionBtnClass}" data-jog="x+">X+</button>`,
      `<button type="button" class="${motionBtnClass}" data-jog="y-">Y-</button>`,
      `<button type="button" class="${motionBtnClass}" data-jog="y+">Y+</button>`,
      `<button type="button" class="${motionBtnClass}" data-jog="z-">Z-</button>`,
      `<button type="button" class="${motionBtnClass}" data-jog="z+">Z+</button>`,
      '<div class="jog-blank"></div>',
      "</div>",
      "</div>",
      `<div class="control-row macros">${macroButtons}</div>`,
      `<div class="control-row chamber">Chamber: ${formatTemp(s.chamber_temp)}</div>`,
      locked ? '<p class="motion-locked-note">Printing - motion locked</p>' : "",
      heaterNote(s.heater_auto_off),
    ].join("");
  }

  function heaterNote(info) {
    if (!info) return "";
    if (info.auto_off_at) {
      const at = String(info.auto_off_at).slice(11, 16);
      return `<p class="meta heater-note">Heaters turn off at ${escapeHtml(at)} unless a print starts.</p>`;
    }
    if (info.message) return `<p class="meta heater-note">${escapeHtml(info.message)}</p>`;
    return "";
  }

  function appendControlCard(status) {
    const target =
      document.getElementById("control") || document.querySelector("aside") || document.body;
    if (!target) return;

    let card = target.querySelector("#control-card");
    if (!card) {
      card = document.createElement("div");
      card.id = "control-card";
      card.className = "card control-card";
      card.addEventListener("click", onControlCardClick);
      target.append(card);
    }

    const doc = new DOMParser().parseFromString(renderControlCard(status), "text/html");
    card.textContent = "";
    while (doc.body.firstElementChild) card.append(doc.body.firstElementChild);

    const form = card.querySelector("form");
    if (form) form.addEventListener("submit", (event) => event.preventDefault());
  }

  async function toggleLight() {
    const button = document.getElementById("light-toggle");
    if (!button || button.classList.contains("disabled")) return;
    const turningOn = button.textContent === "Light on";
    try {
      await SS.api("/api/control/light", {
        method: "POST",
        body: { on: turningOn },
      });
      button.textContent = turningOn ? "Light off" : "Light on";
    } catch (e) {
      SS.showError(e.message);
    }
  }

  async function applyPreset(name) {
    const preset = name === "Off" ? { nozzle: 0, bed: 0 } : PRESET_TEMPS[name];
    if (!preset) {
      SS.showError("Unknown preset");
      return;
    }

    const nozzleInput = document.getElementById("nozzle-target");
    const bedInput = document.getElementById("bed-target");
    if (nozzleInput) nozzleInput.value = String(preset.nozzle);
    if (bedInput) bedInput.value = String(preset.bed);

    try {
      await SS.api("/api/control/temp", {
        method: "POST",
        body: { heater: "extruder", target: preset.nozzle },
      });
      await SS.api("/api/control/temp", {
        method: "POST",
        body: { heater: "bed", target: preset.bed },
      });
    } catch (e) {
      SS.showError(e.message);
    }
  }

  async function sendHome(value) {
    const axes = { all: "XYZ", xy: "XY", z: "Z" }[value];
    if (!axes) return;
    try {
      await SS.api("/api/control/home", {
        method: "POST",
        body: { axes },
      });
    } catch (e) {
      SS.showError(e.message);
    }
  }

  async function sendJog(value) {
    const select = document.getElementById("jog-step");
    const step = Number(select ? select.value : 1);
    const axis = String(value).slice(0, 1).toUpperCase();
    const direction = String(value).includes("+") ? 1 : -1;
    const distance = step * direction;

    if (axis === "Z" && Math.abs(distance) > 10) {
      SS.showError("Z jog max is 10");
      return;
    }

    try {
      await SS.api("/api/control/jog", {
        method: "POST",
        body: { axis, distance },
      });
    } catch (e) {
      SS.showError(e.message);
    }
  }

  async function sendMacro(name) {
    try {
      await SS.api("/api/control/macro", {
        method: "POST",
        body: { name },
      });
    } catch (e) {
      SS.showError(e.message);
    }
  }

  function onControlCardClick(event) {
    const button = event.target.closest("button");
    if (!button || button.classList.contains("disabled")) return;

    if (button.dataset.preset !== undefined) {
      applyPreset(button.dataset.preset);
      return;
    }
    if (button.dataset.home !== undefined) {
      sendHome(button.dataset.home);
      return;
    }
    if (button.dataset.jog !== undefined) {
      sendJog(button.dataset.jog);
      return;
    }
    if (button.dataset.macro !== undefined) {
      sendMacro(button.dataset.macro);
    }
  }

  function updateLightToggle(status) {
    const button = document.getElementById("light-toggle");
    if (!button) return;
    button.textContent = status && status.light ? "Light off" : "Light on";
  }

  async function pollControl() {
    if (document.visibilityState !== "visible" || controlPollInFlight) return;
    controlPollInFlight = true;
    try {
      const status = await SS.api("/api/control/status");
      controlStatus = status;
      appendControlCard(status);
      updateLightToggle(status);
    } catch (e) {
      SS.showError(e.message);
    } finally {
      controlPollInFlight = false;
    }
  }

  function startControlPolling() {
    if (controlPollTimer !== null || document.visibilityState !== "visible") return;
    controlPollTimer = setInterval(pollControl, 2000);
    pollControl();
  }

  function stopControlPolling() {
    if (controlPollTimer !== null) {
      clearInterval(controlPollTimer);
      controlPollTimer = null;
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") startControlPolling();
    else stopControlPolling();
  });

  function externalCard(slot, spools) {
    const card = SS.el("div", { class: slot.present ? "card slot" : "card slot empty" });
    if (!slot.present) card.style.border = "1px dashed var(--border)";

    const row = topRow(slot);
    const spans = row.querySelectorAll("span");
    if (spans.length) {
      spans[0].textContent = "External";
      for (let i = 1; i < spans.length; i += 1) spans[i].remove();
    } else {
      row.append(SS.el("span", { class: "meta" }, "External"));
    }
    card.append(row);

    const spool = slot.spool;
    if (spool) {
      const info = SS.el("div", { class: "slot-info" });
      info.style.display = "flex";
      info.style.alignItems = "center";
      info.style.gap = "8px";
      info.style.flexWrap = "wrap";
      info.append(SS.el("span", {}, spoolText(spool) || ""));
      if (spool.place && spool.place.kind === "storage") {
        info.append(SS.el("span", { class: "meta" }, "from " + spool.place.label.replace(/ · feeding$/, "")));
      }
      info.append(
        SS.el(
          "button",
          {
            class: "btn",
            onclick: async () => {
              try {
                await SS.api(`/api/spools/${spool.id}/unload`, {
                  method: "POST",
                  body: { slot_id: null },
                });
                await load();
              } catch (err) {
                SS.showError(err.message);
              }
            },
          },
          "Unload"
        )
      );
      card.append(info);
      const pl = printerExternalLine();
      if (pl) card.append(pl);
      const fb = feedBox();
      if (fb) card.append(fb);
      return card;
    }

    const select = SS.el("select", {});
    select.style.minWidth = "0";
    select.style.flex = "1 1 120px";
    (Array.isArray(spools) ? spools : []).forEach((s) => {
      select.append(SS.el("option", { value: String(s.id) }, s.label || "Spool " + s.id));
    });

    const info = SS.el("div", { class: "slot-info" });
    info.style.display = "flex";
    info.style.alignItems = "center";
    info.style.gap = "8px";
    info.style.flexWrap = "wrap";
    info.append(
      select,
      SS.el(
        "button",
        {
          class: "btn",
          onclick: async () => {
            const id = Number(select.value);
            if (!id) return;
            try {
              await SS.loadSpool(id);
              await load();
            } catch (err) {
              SS.showError(err.message);
            }
          },
        },
        "Load"
      )
    );
    card.append(info);
    const pl2 = printerExternalLine();
    if (pl2) card.append(pl2);
    const fb2 = feedBox();
    if (fb2) card.append(fb2);
    return card;
  }

  function spoolCard(slot, spools) {
    const card = SS.el("div", { class: slot.present ? "card slot" : "card slot empty" });
    if (!slot.present) card.style.border = "1px dashed var(--border)";
    card.append(topRow(slot));

    if (slot.needs_match) {
      card.append(assignRow(slot.n, spools, load));
      return card;
    }

    if (!slot.spool) {
      card.append(SS.el("div", { class: "meta" }, "Empty"));
      return card;
    }

    const remaining = remainingG(slot);
    const pct = Number(slot.spool.percent) || 0;
    const low = isLow(slot);

    const info = SS.el("div", { class: "slot-info" });
    info.style.display = "flex";
    info.style.alignItems = "center";
    info.style.gap = "8px";
    info.append(SS.el("span", {}, SS.grams(remaining) + " · " + pct + "%"));

    const bar = SS.el("div", { class: low ? "bar low" : "bar" });
    bar.style.flex = "1";
    const fill = SS.el("span", {});
    fill.style.width = pct + "%";
    bar.append(fill);
    info.append(bar);

    if (low) info.append(SS.el("span", { class: "badge warn" }, "LOW"));
    card.append(info);
    return card;
  }

  // Print-from storage (e.g. the S4 dryer, the TPU holder): every place that can feed the
  // printer, with its spools and a Load button, so loading doesn't need a dropdown.
  function printFromPlaces(storage) {
    const places = [];
    ((storage && storage.groups) || []).forEach((g) => {
      const slots = (g.slots || []).filter((sl) => sl.print_from);
      if (slots.length) places.push({ name: g.name, slots, standalone: false });
    });
    ((storage && storage.standalone) || []).forEach((sl) => {
      if (sl.print_from) places.push({ name: sl.name, slots: [sl], standalone: true });
    });
    return places;
  }

  function placeCard(place) {
    const card = SS.el("div", { class: place.slots.length > 1 ? "card slot print-from wide" : "card slot print-from" });
    const head = SS.el("div", { class: "slot-top" });
    head.append(SS.el("strong", {}, place.name));
    const mats = (place.slots[0] && place.slots[0].materials) || [];
    if (mats.length) head.append(SS.el("span", { class: "meta" }, " · " + mats.join(", ")));
    card.append(head);
    const pendingId = lastFeed && lastFeed.pending ? lastFeed.pending.spool_id : null;
    place.slots.forEach((sl) => {
      const row = SS.el("div", { class: "pf-row" });
      if (!place.standalone) row.append(SS.el("span", { class: "meta pf-pos" }, String(sl.position || sl.name)));
      const sp = sl.spool;
      if (!sp) {
        row.append(SS.el("span", { class: "meta" }, "Empty"));
        card.append(row);
        return;
      }
      const dot = SS.el("span", { class: "swatch sm" });
      dot.style.background = /^#[0-9A-Fa-f]{6}$/.test(sp.colour_hex || "") ? sp.colour_hex : "#ccc";
      const txt = SS.el("span", { class: "pf-name" }, spoolText(sp));
      const grams = SS.el("span", { class: "meta" }, SS.grams(sp.remaining_g));
      txt.title = spoolText(sp);
      row.append(dot, txt, grams);
      if (sl.feeding) {
        row.append(SS.el("span", { class: "badge feeding" }, "Feeding"));
      } else if (pendingId === sp.id) {
        row.append(SS.el("span", { class: "badge muted" }, "Ready to load"));
      } else {
        row.append(
          SS.el(
            "button",
            {
              class: "btn small",
              onclick: async () => {
                try {
                  await SS.loadSpool(sp.id);
                  await load();
                } catch (err) {
                  SS.showError(err.message);
                }
              },
            },
            "Load"
          )
        );
      }
      card.append(row);
    });
    return card;
  }

  async function renderSlots(slots) {
    const grid = document.getElementById("slots");
    if (!grid) return;
    grid.textContent = "";

    const normalized = (Array.isArray(slots) ? slots : Object.values(slots || {})).map(normalizeSlot);
    const byNumber = new Map();
    normalized.forEach((slot) => {
      if (!Number.isNaN(slot.n)) byNumber.set(slot.n, slot);
    });

    const numbers = collectSlotNumbers(slots);
    const needsMatch = normalized.some((slot) => slot.needs_match);
    const slot0 = byNumber.get(0) || null;
    const needsExternalSpools = !slot0 || !slot0.spool;
    let spools = [];
    if (needsMatch || needsExternalSpools) {
      try {
        spools = await SS.api("/api/spools?archived=0");
      } catch (e) {
        SS.showError(e.message);
        return;
      }
    }

    numbers.forEach((n) => {
      const slot = byNumber.get(n) || {
        n,
        label: n === 0 ? "External" : null,
        present: false,
        spool: null,
        needs_match: false,
        colour_hex: "",
      };
      if (n === 0) {
        grid.append(externalCard(slot, spools));
      } else if (!slot.present && !slot.needs_match) {
        grid.append(emptyCard(n, slot.label));
      } else {
        grid.append(spoolCard(slot, spools));
      }
    });

    let storage = null;
    try {
      storage = await SS.api("/api/storage");
    } catch (e) {
      storage = null;
    }
    printFromPlaces(storage).forEach((place) => grid.append(placeCard(place)));
  }

  function renderPrinter(printer) {
    const card = document.getElementById("printer");
    if (!card) return;
    card.textContent = "";
    card.append(SS.el("h2", {}, "Printer"));

    const p = printer || {};
    const state = p.state || (p.connected ? "standby" : "offline");
    const badgeClass =
      "badge" +
      (!p.connected || state === "error" || state === "offline" || state === "cancelled"
        ? " muted"
        : "");
    card.append(SS.el("div", { class: "printer-state" }, SS.el("span", { class: badgeClass }, state)));
    card.append(SS.el("div", { class: "meta" }, p.filename || "No print"));

    const progress = Number(p.progress || 0);
    const pct = Math.max(0, Math.min(100, Math.round(progress * 100)));
    const bar = SS.el("div", { class: "bar" });
    const fill = SS.el("span", {});
    fill.style.width = pct + "%";
    bar.append(fill);
    const progressRow = SS.el("div", { class: "printer-progress" });
    progressRow.style.display = "flex";
    progressRow.style.alignItems = "center";
    progressRow.style.gap = "8px";
    progressRow.append(bar, SS.el("span", { class: "meta" }, pct + "%"));
    card.append(progressRow);

    const current = p.current;
    if (current && current.needed) {
      const items = neededItems(current.needed);
      if (items.length) {
        const list = SS.el("div", { class: "printer-needed" });
        items.forEach((item) => {
          const label =
            item.label !== undefined && item.label !== null && item.label !== ""
              ? item.label
              : item.slot_no !== undefined
                ? String(item.slot_no)
                : "";
          const grams =
            item.amount !== undefined
              ? item.amount
              : item.needed_g !== undefined
                ? item.needed_g
                : item.grams;
          list.append(
            SS.el(
              "div",
              { class: "meta" },
              "Slot " + label + ": " + SS.grams(grams) + " still needed"
            )
          );
        });
        card.append(list);
      }
    }

    card.append(
      SS.el(
        "div",
        { class: "meta" },
        "Adapter: " + (p.adapter || "unknown") + " · " + (p.connected ? "connected" : "offline")
      )
    );
  }

  function renderCamera(printer, status) {
    const card = document.getElementById("camera");
    if (!card) return;
    card.textContent = "";
    card.append(SS.el("h2", {}, "Camera"));
    card.append(
      SS.el(
        "button",
        {
          id: "light-toggle",
          class: "btn",
          type: "button",
          onclick: () => toggleLight(),
        },
        status && status.light ? "Light off" : "Light on"
      )
    );

    const url = cameraFrameSrc(printer);
    if (url) {
      const frame = SS.el("iframe", { src: url, title: "Camera" });
      frame.style.width = "100%";
      frame.style.aspectRatio = "16/9";
      frame.style.border = "0";
      card.append(frame);
    } else {
      card.append(SS.el("div", { class: "meta" }, "Camera not configured - set it in Settings."));
    }
  }

  let lastPrinter = null;
  let lastFeed = null;

  async function feedAction(fn) {
    try {
      await fn();
      await load();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  // Ready to load / printer loading / "which spool?" / what was picked - under the External card
  function feedBox() {
    const f = lastFeed;
    if (!f || !f.enabled) return null;
    const box = SS.el("div", { class: "feed-box" });
    const btn = (text, fn, primary) =>
      SS.el("button", { class: "btn" + (primary ? " primary" : ""), type: "button", onclick: () => feedAction(fn) }, text);
    const row = (...kids) => {
      const r = SS.el("div", { class: "control-row" });
      kids.forEach((k) => r.append(k));
      return r;
    };

    if (f.phase === "load") box.append(SS.el("div", { class: "feed-msg" }, "Printer is loading filament…"));
    if (f.phase === "unload") box.append(SS.el("div", { class: "feed-msg" }, "Printer is unloading filament…"));

    if (f.pending && f.pending.spool) {
      box.append(SS.el("div", { class: "feed-msg feed-ready" },
        "Ready to load: " + (f.pending.spool.label || "spool") + " - press Load on the printer and feed it."));
      box.append(row(btn("Cancel", () => SS.api("/api/feed/pending", { method: "DELETE" }))));
    }

    if (f.ask) {
      box.append(SS.el("div", { class: "feed-msg" }, f.ask.message));
      const sel = SS.el("select", {});
      (f.ask.suggestions || []).forEach((s) => {
        const where = s.place && s.place.label ? " - " + s.place.label : "";
        sel.append(SS.el("option", { value: String(s.id) }, (s.label || "Spool " + s.id) + where));
      });
      if (!sel.firstChild) sel.append(SS.el("option", { value: "" }, "No matching spools"));
      box.append(sel);
      box.append(row(
        btn("This one", async () => {
          const id = Number(sel.value);
          if (id) await SS.api("/api/spools/" + id + "/load", { method: "POST", body: { loaded_on_printer: true } });
        }, true),
        btn("Not listed", () => SS.api("/api/feed/ask", { method: "DELETE" }))
      ));
    }

    const ev = f.last_event;
    if (ev && ev.message && !f.pending && !f.ask) {
      const when = ev.at ? String(ev.at).slice(11, 16) + " " : "";
      box.append(SS.el("div", { class: "meta" }, when + ev.message));
      if (ev.spool_id && /picked/.test(ev.message)) {
        box.append(row(btn("Undo", () => SS.api("/api/feed/undo", { method: "POST" }))));
      }
    }
    return box.childNodes.length ? box : null;
  }

  function printerExternalLine() {
    const ext = lastPrinter && lastPrinter.external;
    if (!ext) return null;
    const line = SS.el("div", { class: "meta printer-external" });
    const dot = SS.el("span", {});
    dot.style.display = "inline-block";
    dot.style.width = "10px";
    dot.style.height = "10px";
    dot.style.borderRadius = "50%";
    dot.style.marginRight = "6px";
    dot.style.verticalAlign = "middle";
    dot.style.background = /^#[0-9A-Fa-f]{6}$/.test(ext.colour_hex || "") ? ext.colour_hex : "transparent";
    line.append("Printer set to: ", dot, (ext.vendor ? ext.vendor + " " : "") + (ext.type || ext.name || "?"));
    return line;
  }

  async function load() {
    try {
      SS.clearError();
      const [slots, printer] = await Promise.all([
        SS.api("/api/slots"),
        SS.api("/api/printer"),
      ]);
      let status = controlStatus;
      try {
        status = await SS.api("/api/control/status");
        controlStatus = status;
      } catch (e) {
        status = controlStatus || { online: false };
      }
      lastPrinter = printer || null;
      try {
        lastFeed = await SS.api("/api/feed");
      } catch (e) {
        lastFeed = null;
      }
      await renderSlots(slots);
      renderPrinter(printer);
      renderCamera(printer, status);
      appendControlCard(status);
      updateLightToggle(status);
      startControlPolling();
    } catch (e) {
      SS.showError(e.message);
    }
  }

  function startPolling() {
    if (pollTimer === null) pollTimer = setInterval(load, 10000);
  }

  function stopPolling() {
    if (pollTimer !== null) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function connect() {
    try {
      const protocol = location.protocol === "https:" ? "wss://" : "ws://";
      const token = localStorage.getItem("spoolsync_token");
      const wsPath = token ? "/ws?token=" + encodeURIComponent(token) : "/ws";
      ws = new WebSocket(protocol + location.host + wsPath);
      ws.onopen = () => stopPolling();
      ws.onmessage = (event) => {
        const data = typeof event.data === "string" ? event.data : JSON.stringify(event.data);
        if (data !== "hello") debounce(load, 300);
      };
      ws.onclose = () => {
        ws = null;
        startPolling();
      };
    } catch (e) {
      ws = null;
      startPolling();
    }
  }

  connect();
  load();
})();
