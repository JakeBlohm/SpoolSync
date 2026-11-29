(function () {
  const {
    normalizeSlot,
    collectSlotNumbers,
    spoolText,
    remainingG,
    isLow,
    neededItems,
    debounce,
    formatTemp,
    isMotionLocked,
    cameraFrameSrc,
    PRESET_TEMPS,
  } = DH;

  let pollTimer = null;
  let ws = null;
  let controlPollTimer = null;
  let controlStatus = null;
  let controlInFlight = false;
  let lastPrinter = null;
  let lastFeed = null;
  let jogStep = 10;

  const $ = (id) => document.getElementById(id);

  async function act(fn, reload = true) {
    // show the press straight away: the clicked button greys out until the action is done
    const btn = document.activeElement && document.activeElement.tagName === "BUTTON" ? document.activeElement : null;
    if (btn) btn.disabled = true;
    try {
      await fn();
      if (reload) await load();
    } catch (err) {
      SS.showError(err.message);
    } finally {
      if (btn && btn.isConnected) btn.disabled = false;
    }
  }

  function button(text, onclick, cls) {
    return SS.el("button", { class: "btn" + (cls ? " " + cls : ""), type: "button", onclick }, text);
  }

  // ---------------------------------------------------------------------------------------
  // Printer / current job
  // ---------------------------------------------------------------------------------------
  let thumbPath = null;

  function renderPrinter(p) {
    const card = $("printer");
    if (!card) return;
    p = p || {};
    const job = p.job || null;
    const state = p.connected ? p.state || "standby" : "offline";
    const printing = state === "printing" || state === "paused";

    let thumb = card.querySelector(".job-thumb");
    if (!thumb) {
      card.textContent = "";
      thumb = SS.el("div", { class: "job-thumb" });
      card.append(thumb, SS.el("div", { class: "job-main" }));
    }
    const path = job ? job.path : null;
    if (path !== thumbPath) {
      thumbPath = path;
      thumb.style.backgroundImage = "";
      thumb.textContent = "🖨";
      if (path) {
        const img = new Image();
        const url = "/api/files/thumb?path=" + encodeURIComponent(path);
        img.onload = () => {
          if (thumbPath !== path) return;
          thumb.textContent = "";
          thumb.style.backgroundImage = `url("${url}")`;
        };
        img.src = url;
      }
    }

    const main = card.querySelector(".job-main");
    main.textContent = "";
    const title = SS.el("div", { class: "job-title" });
    title.append(
      SS.el("span", { class: "badge state-" + state }, stateText(state)),
      SS.el("span", { class: "job-name", title: job ? job.path : "" }, job ? job.name : printing ? "Printing" : "No print running")
    );
    main.append(title);
    if (job && job.folder) main.append(SS.el("div", { class: "meta job-folder" }, "📁 " + job.folder));
    if (!job && !p.connected) main.append(SS.el("div", { class: "meta job-folder" }, "Can't reach the printer (" + (p.host || p.adapter || "?") + ")"));

    if (job) {
      const pct = Math.max(0, Math.min(100, (Number(job.progress) || 0) * 100));
      const bar = SS.el("div", { class: "bar big accent" });
      const fill = SS.el("span", {});
      fill.style.width = pct.toFixed(1) + "%";
      bar.append(fill);
      const row = SS.el("div", { class: "job-progress" });
      row.append(bar, SS.el("span", { class: "job-pct" }, Math.floor(pct) + "%"));
      main.append(row);

      const stats = SS.el("div", { class: "job-stats" });
      const stat = (label, value) => {
        const s = SS.el("div", { class: "stat" });
        s.append(SS.el("b", {}, value), SS.el("span", {}, label));
        stats.append(s);
      };
      stat("Printing for", SS.duration(job.print_duration));
      if (state === "printing") stat("Time left", job.time_left === null ? "estimating…" : "~" + SS.duration(job.time_left));
      if (state === "printing" && job.time_left !== null) {
        const eta = new Date(Date.now() + job.time_left * 1000);
        stat("Done at", eta.toTimeString().slice(0, 5));
      }
      if (job.filament_used_m) stat("Filament", job.filament_used_m.toFixed(1) + " m");
      main.append(stats);
      if (job.warning) main.append(SS.el("div", { class: "job-warning" }, "⚠ " + job.warning));
    }

    const current = p.current;
    if (current && current.needed) {
      neededItems(current.needed).forEach((item) => {
        const grams = item.amount !== undefined ? item.amount : item.needed_g !== undefined ? item.needed_g : item.grams;
        const label = item.label || (item.slot_no !== undefined ? String(item.slot_no) : "");
        main.append(SS.el("div", { class: "meta" }, "Slot " + label + ": " + SS.grams(grams) + " still needed"));
      });
    }
  }

  function stateText(state) {
    return (
      { printing: "Printing", paused: "Paused", complete: "Finished", standby: "Ready", cancelled: "Cancelled",
        error: "Error", offline: "Offline" }[state] || SS.cap(state)
    );
  }

  // ---------------------------------------------------------------------------------------
  // Camera - built once, only rebuilt if the source changes (no reconnect every refresh)
  // ---------------------------------------------------------------------------------------
  let cameraSrc = null;

  function renderCamera(printer, status) {
    const card = $("camera");
    if (!card) return;
    if (!card.querySelector(".card-head")) {
      card.textContent = "";
      const head = SS.el("div", { class: "card-head" });
      head.append(
        SS.el("h2", {}, "Camera"),
        SS.el("button", { id: "light-toggle", class: "btn small", type: "button", onclick: toggleLight }, "💡 Light")
      );
      card.append(head, SS.el("div", { class: "cam-body" }));
    }
    updateLightToggle(status);

    const url = cameraFrameSrc(printer);
    if (url === cameraSrc) return;
    cameraSrc = url;
    const body = card.querySelector(".cam-body");
    body.textContent = "";
    if (url) {
      body.append(SS.el("iframe", { src: url, title: "Camera", class: "cam-frame", allow: "autoplay; fullscreen" }));
    } else {
      body.append(SS.el("div", { class: "meta" }, "Camera not configured - set it in Settings."));
    }
  }

  function updateLightToggle(status) {
    const b = $("light-toggle");
    if (!b) return;
    const on = !!(status && status.light);
    b.classList.toggle("active", on);
    b.dataset.on = on ? "1" : "0";
    b.textContent = on ? "💡 Light on" : "💡 Light off";
    b.disabled = !(status && status.online);
  }

  async function toggleLight() {
    const b = $("light-toggle");
    const turningOn = b.dataset.on !== "1";
    await act(async () => {
      await SS.api("/api/control/light", { method: "POST", body: { on: turningOn } });
      updateLightToggle({ ...(controlStatus || {}), online: true, light: turningOn });
    }, false);
  }

  // ---------------------------------------------------------------------------------------
  // Control - built once, values updated in place so typing a target isn't interrupted
  // ---------------------------------------------------------------------------------------
  function controlLocked(s) {
    return isMotionLocked(s) || (s && (s.state === "printing" || s.state === "paused"));
  }

  function tempTile(key, label, max) {
    const tile = SS.el("div", { class: "temp-tile", "data-heater": key });
    const input = SS.el("input", { type: "number", min: "0", max: String(max), step: "1", inputmode: "numeric", "aria-label": label + " target" });
    const set = button("Set", () => setTemp(key, input.value), "small");
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") setTemp(key, input.value);
    });
    input.addEventListener("input", () => (input.dataset.dirty = "1"));
    const setRow = SS.el("div", { class: "t-set" });
    setRow.append(input, set);
    tile.append(SS.el("div", { class: "t-label" }, label), SS.el("div", { class: "t-now" }, "–"), SS.el("div", { class: "meta t-target" }, ""));
    if (key !== "chamber") tile.append(setRow);
    return tile;
  }

  async function setTemp(key, value) {
    const target = Number(value);
    if (!Number.isFinite(target) || target < 0) return SS.showError("Enter a temperature");
    await act(async () => {
      await SS.api("/api/control/temp", { method: "POST", body: { heater: key === "nozzle" ? "extruder" : "bed", target } });
      const input = document.querySelector(`.temp-tile[data-heater="${key}"] input`);
      if (input) delete input.dataset.dirty;
      await pollControl();
    }, false);
  }

  function buildControl(card) {
    card.textContent = "";
    card.addEventListener("click", onControlClick);
    const head = SS.el("div", { class: "card-head" });
    head.append(SS.el("h2", {}, "Control"), SS.el("span", { class: "meta control-state" }, ""));
    const temps = SS.el("div", { class: "temps-grid" });
    temps.append(tempTile("nozzle", "Nozzle", 300), tempTile("bed", "Bed", 110), tempTile("chamber", "Chamber", 0));

    const presets = SS.el("div", { class: "control-row presets" });
    presets.append(
      SS.el("button", { class: "btn small", type: "button", "data-preset": "PLA" }, "PLA 210/60"),
      SS.el("button", { class: "btn small", type: "button", "data-preset": "PETG" }, "PETG 240/80"),
      SS.el("button", { class: "btn small", type: "button", "data-preset": "Off" }, "Heaters off")
    );

    const seg = SS.el("div", { class: "seg jog-step" });
    [0.1, 1, 10, 50].forEach((v) => {
      seg.append(SS.el("button", { type: "button", "data-step": String(v), class: v === jogStep ? "on" : "" }, String(v)));
    });
    const grid = SS.el("div", { class: "jog-grid" });
    const jb = (label, jog, title) => SS.el("button", { class: "btn motion", type: "button", "data-jog": jog, title: title || "" }, label);
    grid.append(
      SS.el("span", {}), jb("▲", "y+", "Y+"), SS.el("span", {}),
      jb("◀", "x-", "X-"), SS.el("button", { class: "btn motion home-btn", type: "button", "data-home": "all", title: "Home all" }, "⌂"), jb("▶", "x+", "X+"),
      SS.el("span", {}), jb("▼", "y-", "Y-"), SS.el("span", {})
    );
    const z = SS.el("div", { class: "jog-z" });
    z.append(jb("Z+", "z+", "Bed down / nozzle up"), SS.el("button", { class: "btn motion", type: "button", "data-home": "z", title: "Home Z" }, "⌂Z"), jb("Z−", "z-"));
    const pad = SS.el("div", { class: "jog-pad" });
    const homeCol = SS.el("div", { class: "control-row" });
    homeCol.style.flexDirection = "column";
    homeCol.style.alignItems = "stretch";
    homeCol.append(
      SS.el("button", { class: "btn small motion", type: "button", "data-home": "all" }, "Home all"),
      SS.el("button", { class: "btn small motion", type: "button", "data-home": "xy" }, "Home XY")
    );
    pad.append(grid, z, homeCol);

    card.append(
      head,
      temps,
      presets,
      SS.el("div", { class: "control-label" }, "Move (mm)"),
      SS.el("div", { class: "control-row" }, seg),
      pad,
      SS.el("div", { class: "control-row macros" }),
      SS.el("p", { class: "meta locked-note" }, ""),
      SS.el("p", { class: "meta heater-note" }, "")
    );
  }

  function updateControl(s) {
    const card = $("control");
    if (!card) return;
    if (!s || !s.online) {
      card.dataset.built = "";
      card.textContent = "";
      card.append(SS.el("h2", {}, "Control"), SS.el("p", { class: "meta" }, "Printer offline"));
      return;
    }
    if (card.dataset.built !== "1") {
      buildControl(card);
      card.dataset.built = "1";
    }
    const heat = (key) => {
      const tile = card.querySelector(`.temp-tile[data-heater="${key}"]`);
      const src = key === "nozzle" ? s.extruder : key === "bed" ? s.bed : null;
      const now = key === "chamber" ? s.chamber_temp : src && src.temp;
      const target = src ? Number(src.target) || 0 : 0;
      const nowEl = tile.querySelector(".t-now");
      nowEl.textContent = now === null || now === undefined ? "–" : Math.round(now) + "°C";
      nowEl.classList.toggle("heating", target > 0 && now !== null && Math.abs(target - now) > 3);
      tile.querySelector(".t-target").textContent = key === "chamber" ? "" : target > 0 ? "target " + Math.round(target) + "°C" : "off";
      const input = tile.querySelector("input");
      if (input && document.activeElement !== input && !input.dataset.dirty) input.value = target ? String(Math.round(target)) : "";
    };
    ["nozzle", "bed", "chamber"].forEach(heat);

    const locked = controlLocked(s);
    card.querySelectorAll(".motion").forEach((b) => (b.disabled = locked));
    card.querySelector(".locked-note").textContent = locked ? "Printing - movement is locked." : "";
    card.querySelector(".control-state").textContent = s.homed_axes ? "homed " + s.homed_axes.toUpperCase() : "not homed";

    const macros = (s.macros || []).map((m) => (typeof m === "string" ? m : m && m.name)).filter(Boolean);
    const box = card.querySelector(".macros");
    if (box.dataset.list !== macros.join("|")) {
      box.dataset.list = macros.join("|");
      box.textContent = "";
      macros.forEach((m) => box.append(SS.el("button", { class: "btn small motion", type: "button", "data-macro": m }, m)));
    }
    box.querySelectorAll("button").forEach((b) => (b.disabled = locked));

    const info = s.heater_auto_off;
    const note = card.querySelector(".heater-note");
    note.textContent = info && info.auto_off_at
      ? "Heaters turn off at " + String(info.auto_off_at).slice(11, 16) + " unless a print starts."
      : info && info.message ? info.message : "";
  }

  async function onControlClick(event) {
    const b = event.target.closest("button");
    if (!b || b.disabled) return;
    if (b.dataset.step) {
      jogStep = Number(b.dataset.step);
      b.parentElement.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
      return;
    }
    if (b.dataset.preset !== undefined) {
      const preset = b.dataset.preset === "Off" ? { nozzle: 0, bed: 0 } : PRESET_TEMPS[b.dataset.preset];
      return act(async () => {
        await SS.api("/api/control/temp", { method: "POST", body: { heater: "extruder", target: preset.nozzle } });
        await SS.api("/api/control/temp", { method: "POST", body: { heater: "bed", target: preset.bed } });
        document.querySelectorAll(".temp-tile input").forEach((i) => delete i.dataset.dirty);
        await pollControl();
      }, false);
    }
    if (b.dataset.home !== undefined) {
      const axes = { all: "XYZ", xy: "XY", z: "Z" }[b.dataset.home];
      return act(() => SS.api("/api/control/home", { method: "POST", body: { axes } }), false);
    }
    if (b.dataset.jog !== undefined) {
      const axis = b.dataset.jog.charAt(0).toUpperCase();
      let distance = jogStep * (b.dataset.jog.includes("+") ? 1 : -1);
      if (axis === "Z" && Math.abs(distance) > 10) distance = Math.sign(distance) * 10;
      return act(() => SS.api("/api/control/jog", { method: "POST", body: { axis, distance } }), false);
    }
    if (b.dataset.macro !== undefined) {
      return act(() => SS.api("/api/control/macro", { method: "POST", body: { name: b.dataset.macro } }), false);
    }
  }

  async function pollControl() {
    if (document.visibilityState !== "visible" || controlInFlight) return;
    controlInFlight = true;
    try {
      controlStatus = await SS.api("/api/control/status");
    } catch (e) {
      controlStatus = { online: false };
    } finally {
      controlInFlight = false;
    }
    updateControl(controlStatus);
    updateLightToggle(controlStatus);
  }

  function startControlPolling() {
    if (controlPollTimer !== null || document.visibilityState !== "visible") return;
    controlPollTimer = setInterval(pollControl, 2000);
  }

  function stopControlPolling() {
    if (controlPollTimer !== null) {
      clearInterval(controlPollTimer);
      controlPollTimer = null;
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      startControlPolling();
      pollControl();
    } else stopControlPolling();
  });

  // ---------------------------------------------------------------------------------------
  // Filament: CFS slots, the external holder, every print-from storage place
  // ---------------------------------------------------------------------------------------
  function spoolLine(spool, extra) {
    const line = SS.el("div", { class: "spool-line" });
    const text = SS.el("div", { class: "sl-text" });
    text.append(SS.el("div", { class: "sl-name", title: spoolText(spool) }, spoolTitle(spool)));
    text.append(SS.el("div", { class: "meta" }, [spool.brand, SS.grams(spool.remaining_g) + " left"].filter(Boolean).join(" · ")));
    line.append(SS.swatch(spool, "lg"), text);
    if (extra) line.append(extra);
    return line;
  }

  function spoolTitle(s) {
    // the name without the brand (the brand is shown next to it)
    return SS.spoolName({ ...s, brand: "" });
  }

  function printerExternalLine() {
    const ext = lastPrinter && lastPrinter.external;
    if (!ext) return null;
    const line = SS.el("div", { class: "meta printer-external" });
    const chip = SS.swatch({ colour_hex: ext.colour_hex, colour_name: "" }, "sm");
    line.append("Printer set to ", chip, (ext.vendor ? ext.vendor + " " : "") + (ext.type || ext.name || "?"));
    return line;
  }

  function feedBox() {
    const f = lastFeed;
    if (!f || !f.enabled) return null;
    const box = SS.el("div", { class: "feed-box" });
    const row = (...kids) => {
      const r = SS.el("div", { class: "btn-group" });
      kids.forEach((k) => r.append(k));
      return r;
    };
    if (f.phase === "load") box.append(SS.el("div", { class: "feed-msg" }, "⏳ Printer is loading filament…"));
    if (f.phase === "unload") box.append(SS.el("div", { class: "feed-msg" }, "⏳ Printer is unloading filament…"));
    if (f.pending && f.pending.spool) {
      box.append(SS.el("div", { class: "feed-msg feed-ready" }, "Ready to load: " + (f.pending.spool.label || "spool") + " - press Load on the printer and feed it."));
      const pendingId = f.pending.spool_id;
      box.append(row(
        button("It's already loaded", () => act(() => SS.api("/api/spools/" + pendingId + "/load",
          { method: "POST", body: { loaded_on_printer: true } })), "small primary"),
        button("Cancel", () => act(() => SS.api("/api/feed/pending", { method: "DELETE" })), "small")
      ));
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
        button("This one", () => act(async () => {
          const id = Number(sel.value);
          if (id) await SS.api("/api/spools/" + id + "/load", { method: "POST", body: { loaded_on_printer: true } });
        }), "small primary"),
        button("Not listed", () => act(() => SS.api("/api/feed/ask", { method: "DELETE" })), "small")
      ));
    }
    const ev = f.last_event;
    if (ev && ev.message && !f.pending && !f.ask) {
      const when = ev.at ? String(ev.at).slice(11, 16) + " " : "";
      box.append(SS.el("div", { class: "meta" }, when + ev.message));
      if (ev.spool_id && /picked/.test(ev.message)) {
        box.append(row(button("Undo", () => act(() => SS.api("/api/feed/undo", { method: "POST" })), "small")));
      }
    }
    return box.childNodes.length ? box : null;
  }

  function externalCard(slot, spools) {
    const card = SS.el("div", { class: "card slot external" });
    const head = SS.el("div", { class: "slot-head" });
    head.append(SS.el("span", { class: "slot-title" }, "On the printer"), SS.el("span", { class: "slot-kind" }, "External"));
    card.append(head);

    const spool = slot.spool;
    if (spool) {
      const unload = button("Unload", () => act(() => SS.api(`/api/spools/${spool.id}/unload`, { method: "POST", body: { slot_id: null } })), "small");
      card.append(spoolLine(spool, unload));
      if (spool.place && spool.place.kind === "storage") {
        card.append(SS.el("div", { class: "meta" }, "Feeding from " + spool.place.label.replace(/ · feeding$/, "")));
      }
    } else {
      card.append(SS.el("div", { class: "meta" }, "Nothing loaded - load a spool here or from a storage place below."));
      const select = SS.el("select", {});
      select.style.flex = "1 1 140px";
      select.style.minWidth = "0";
      (Array.isArray(spools) ? spools : []).forEach((s) => {
        select.append(SS.el("option", { value: String(s.id) }, SS.spoolName(s)));
      });
      const row = SS.el("div", { class: "slot-info" });
      row.append(select, button("Load", () => act(async () => {
        const id = Number(select.value);
        if (id) await SS.loadSpool(id);
      }), "primary small"));
      card.append(row);
    }
    const pl = printerExternalLine();
    if (pl) card.append(pl);
    const fb = feedBox();
    if (fb) card.append(fb);
    return card;
  }

  function cfsCard(slot, spools) {
    const card = SS.el("div", { class: "card slot" + (slot.present ? "" : " empty") });
    const head = SS.el("div", { class: "slot-head" });
    head.append(SS.el("span", { class: "slot-title" }, "Slot " + (slot.label || slot.n)), SS.el("span", { class: "slot-kind" }, "CFS"));
    card.append(head);
    if (slot.needs_match) {
      card.append(SS.el("div", { class: "meta" }, "Unknown spool - which one is it?"));
      card.append(DH.assignRow(slot.n, spools, load, slot.suggestions));
      return card;
    }
    if (!slot.spool) {
      card.append(SS.el("div", { class: "meta" }, slot.present ? "Empty" : "Empty"));
      return card;
    }
    const low = isLow(slot);
    card.append(spoolLine(slot.spool, low ? SS.el("span", { class: "badge warn" }, "Low") : null));
    const pct = Number(slot.spool.percent) || 0;
    const bar = SS.el("div", { class: low ? "bar low" : "bar" });
    const fill = SS.el("span", {});
    fill.style.width = pct + "%";
    bar.append(fill);
    card.append(bar);
    return card;
  }

  function printFromPlaces(storage) {
    const places = [];
    ((storage && storage.groups) || []).forEach((g) => {
      const slots = (g.slots || []).filter((sl) => sl.print_from);
      if (slots.length) places.push({ name: g.name, slots, standalone: false, protection: g.protection });
    });
    ((storage && storage.standalone) || []).forEach((sl) => {
      if (sl.print_from) places.push({ name: sl.name, slots: [sl], standalone: true, protection: sl.protection });
    });
    return places;
  }

  function placeCard(place) {
    const card = SS.el("div", { class: "card slot print-from" + (place.slots.length > 1 ? " wide" : "") });
    const head = SS.el("div", { class: "slot-head" });
    const mats = (place.slots[0] && place.slots[0].materials) || [];
    head.append(
      SS.el("span", { class: "slot-title" }, place.name),
      SS.el("span", { class: "slot-kind" }, place.protection === "drying" ? "Dryer" : place.standalone ? "Holder" : "Storage")
    );
    card.append(head);
    if (mats.length) card.append(SS.el("div", { class: "meta" }, mats.join(", ")));
    const pendingId = lastFeed && lastFeed.pending ? lastFeed.pending.spool_id : null;
    place.slots.forEach((sl) => {
      const row = SS.el("div", { class: "pf-row" });
      if (!place.standalone) row.append(SS.el("span", { class: "pf-pos" }, String(sl.position || sl.name)));
      const sp = sl.spool;
      if (!sp) {
        row.append(SS.el("span", { class: "meta" }, "Empty"));
        card.append(row);
        return;
      }
      row.append(
        SS.swatch(sp, "md"),
        SS.el("span", { class: "pf-name", title: spoolText(sp) }, SS.spoolName(sp)),
        SS.el("span", { class: "meta mono" }, SS.grams(sp.remaining_g))
      );
      if (sl.feeding) row.append(SS.el("span", { class: "badge feeding" }, "Feeding"));
      else if (pendingId === sp.id) row.append(SS.el("span", { class: "badge muted" }, "Ready to load"));
      else row.append(button("Load", () => act(() => SS.loadSpool(sp.id)), "small"));
      card.append(row);
    });
    return card;
  }

  function renderSlots(slots, spools, storage) {
    const grid = $("slots");
    if (!grid) return;
    const normalized = (Array.isArray(slots) ? slots : Object.values(slots || {})).map(normalizeSlot);
    const byNumber = new Map();
    normalized.forEach((slot) => {
      if (!Number.isNaN(slot.n)) byNumber.set(slot.n, slot);
    });

    const frag = document.createDocumentFragment();
    collectSlotNumbers(slots).forEach((n) => {
      const slot = byNumber.get(n) || { n, label: n === 0 ? "External" : null, present: false, spool: null, needs_match: false };
      frag.append(n === 0 ? externalCard(slot, spools) : cfsCard(slot, spools));
    });
    const places = printFromPlaces(storage);
    places.forEach((place) => frag.append(placeCard(place)));
    grid.textContent = "";
    grid.append(frag);
    const note = $("filament-note");
    if (note) {
      const kg = (spools || []).reduce((a, s) => a + (Number(s.remaining_g) || 0), 0);
      note.textContent = (spools || []).length + " spools in stock · " + SS.kg(kg);
    }
  }

  // ---------------------------------------------------------------------------------------
  // One round of requests, all at once (they used to go in three rounds, one after another).
  let loading = null;
  let loadAgain = false;

  async function load() {
    if (loading) {
      loadAgain = true; // a refresh is already running - do one more after it, not several
      return loading;
    }
    loading = (async () => {
      try {
        const [slots, printer, feed, spools, storage] = await Promise.all([
          SS.api("/api/slots"),
          SS.api("/api/printer"),
          SS.api("/api/feed").catch(() => null),
          SS.api("/api/spools?archived=0").catch(() => []),
          SS.api("/api/storage").catch(() => null),
        ]);
        lastPrinter = printer || null;
        lastFeed = feed;
        SS.clearError();
        renderPrinter(printer);
        renderCamera(printer, controlStatus);
        renderSlots(slots, spools, storage);
        maybeConfirmSpools(printer, spools);
      } catch (e) {
        SS.showError(e.message);
      }
    })();
    try {
      await loading;
    } finally {
      loading = null;
    }
    if (loadAgain) {
      loadAgain = false;
      return load();
    }
  }

  // ---- multi-colour print: "Confirm spools" pop-up (once per print; "Later" = this browser tab)
  let confirmShownFor = null;

  async function maybeConfirmSpools(printer, spools) {
    if (!printer || (printer.state !== "printing" && printer.state !== "paused")) return;
    let info;
    try {
      info = await SS.api("/api/print/spools");
    } catch (e) {
      return;
    }
    if (!info || !info.print_id || info.confirmed || !(info.filaments || []).length) return;
    let later = null;
    try { later = sessionStorage.getItem("ss_confirm_later"); } catch (e) { /* ignore */ }
    if (confirmShownFor === info.print_id || later === String(info.print_id)) return;
    confirmShownFor = info.print_id;
    openConfirmSpools(info, Array.isArray(spools) ? spools : []);
  }

  function openConfirmSpools(info, spools) {
    let d = $("dlg-confirm-spools");
    if (!d) {
      d = SS.el("dialog", { id: "dlg-confirm-spools", class: "place-dialog" });
      document.body.append(d);
    }
    d.textContent = "";
    d.append(SS.el("h2", {}, "Confirm spools"));
    d.append(SS.el("p", { class: "meta" }, baseName(info.filename) + " uses " + info.filaments.length +
      " colours. Check each one is charged to the right spool."));
    const selects = [];
    info.filaments.forEach((f) => {
      const row = SS.el("div", { class: "pf-row" });
      row.style.cssText = "display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:6px 0";
      const chip = SS.el("span", { title: f.colour });
      chip.style.cssText = "display:inline-block;width:22px;height:22px;border-radius:6px;border:1px solid var(--border);background:" +
        (/^#[0-9a-f]{6}$/i.test(f.colour) ? f.colour : "#888");
      row.append(chip, SS.el("span", { class: "slot-title" }, f.label),
        SS.el("span", { class: "meta" }, [f.type, f.grams + " g"].filter(Boolean).join(" · ")));
      const sel = SS.el("select", {});
      sel.style.cssText = "flex:1 1 180px;min-width:0";
      sel.append(SS.el("option", { value: "" }, "Not tracked"));
      spools.forEach((s) => sel.append(SS.el("option", { value: String(s.id) }, SS.spoolName(s))));
      sel.value = f.spool_id ? String(f.spool_id) : "";
      selects.push([f.slot_no, sel]);
      row.append(sel);
      d.append(row);
    });
    const actions = SS.el("div", { class: "dialog-actions" });
    actions.append(
      SS.el("button", { type: "button", class: "btn", onclick: () => {
        try { sessionStorage.setItem("ss_confirm_later", String(info.print_id)); } catch (e) { /* ignore */ }
        d.close();
      } }, "Later"),
      SS.el("button", { type: "button", class: "btn primary", onclick: async () => {
        const slots = {};
        selects.forEach(([n, sel]) => { slots[n] = sel.value ? Number(sel.value) : null; });
        try {
          await SS.api("/api/print/spools", { method: "POST", body: { slots } });
          d.close();
          load();
        } catch (e) {
          SS.showError(e.message);
        }
      } }, "Confirm")
    );
    d.append(actions);
    if (!d.open) d.showModal();
  }

  function baseName(p) {
    return String(p || "").slice(String(p || "").lastIndexOf("/") + 1);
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
      ws = new WebSocket(protocol + location.host + (token ? "/ws?token=" + encodeURIComponent(token) : "/ws"));
      ws.onopen = () => stopPolling();
      ws.onmessage = (event) => {
        if (event.data !== "hello") debounce(load, 300);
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

  // job time keeps moving between server events
  setInterval(() => {
    if (lastPrinter && lastPrinter.state === "printing" && document.visibilityState === "visible") {
      SS.api("/api/printer").then((p) => {
        lastPrinter = p;
        renderPrinter(p);
      }).catch(() => {});
    }
  }, 15000);

  connect();
  load();
  pollControl();
  startControlPolling();
})();
