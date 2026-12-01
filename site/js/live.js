// Full-screen camera (live.html): the camera fills the screen (js/camera.js), with the job on top and the
// CFS spools along the bottom - colour, name, grams left, and the K2's Loaded / Loading / Unloading.
// Refreshes when the server says something changed (/ws, as the dashboard does), else every 5 s.
(function () {
  const $ = (id) => document.getElementById(id);
  const TOOLHEAD = { loaded: "Loaded", loading: "Loading…", unloading: "Unloading…", purging: "Purging…", changing: "Changing…" };

  function toolheadState(slot) {
    if (slot.toolhead_state) return slot.toolhead_state;
    return slot.in_toolhead ? "loaded" : null;
  }

  // A spool drawn from above: its colour, a hub, and a ring showing how much is left.
  function spoolDisc(spool) {
    const disc = SS.el("div", { class: "live-disc" + (spool ? "" : " empty") });
    if (spool) {
      const hex = /^#[0-9a-f]{6}$/i.test(spool.colour_hex || "") ? spool.colour_hex : "#888888";
      const bg = SS.colourBackground(spool.colour_style || "", spool.colours || []);
      const pct = Math.max(0, Math.min(100, Number(spool.percent) || 0));
      disc.style.setProperty("--c", hex);
      disc.style.setProperty("--p", pct + "%");
      const fill = SS.el("span", { class: "live-disc-fill" });
      if (bg) fill.style.background = bg;
      disc.append(fill, SS.el("span", { class: "live-disc-hub" }));
      disc.title = Math.round(pct) + "% left";
    }
    return disc;
  }

  function tile(slot, title) {
    const spool = slot.spool || null;
    const th = toolheadState(slot);
    const busy = th === "loading" || th === "unloading" || th === "purging" || th === "changing";
    const t = SS.el("div", { class: "live-tile" + (th === "loaded" ? " loaded" : "") + (busy ? " busy" : "") +
      (spool ? "" : " empty") + (spool && spool.low ? " low" : "") });
    const head = SS.el("div", { class: "live-tile-head" });
    head.append(SS.el("span", { class: "live-slot" }, title));
    if (th) head.append(SS.el("span", { class: "live-state" + (busy ? " busy" : "") }, TOOLHEAD[th] || SS.cap(th) + "…"));
    t.append(head, spoolDisc(spool));
    if (spool) {
      const colour = SS.spoolColourName(spool) || "";
      t.append(
        SS.el("div", { class: "live-name", title: spool.label || "" }, (colour + " " + (spool.material || "")).trim()),
        SS.el("div", { class: "live-brand" }, spool.brand || ""),
        SS.el("div", { class: "live-left" }, SS.grams(spool.remaining_g) + (spool.low ? " · low" : ""))
      );
    } else if (slot.needs_match) {
      t.append(SS.el("div", { class: "live-name" }, "Unknown spool"));
    } else {
      t.append(SS.el("div", { class: "live-name muted" }, "Empty"));
    }
    return t;
  }

  function renderSpools(slots) {
    const box = $("live-spools");
    box.textContent = "";
    const list = Array.isArray(slots) ? slots : [];
    const cfs = list.filter((s) => Number(s.slot_no) > 0);
    const groups = new Map();
    cfs.forEach((s) => {
      const label = s.label || String(s.slot_no);
      const unit = /^\d/.test(label) ? label.replace(/\D.*$/, "") : String(Math.ceil(Number(s.slot_no) / 4));
      if (!groups.has(unit)) groups.set(unit, []);
      groups.get(unit).push(s);
    });
    groups.forEach((items, unit) => {
      const g = SS.el("div", { class: "live-group" });
      g.append(SS.el("div", { class: "live-group-label" }, "CFS " + unit));
      const row = SS.el("div", { class: "live-row" });
      items.forEach((s) => row.append(tile(s, s.label || String(s.slot_no))));
      g.append(row);
      box.append(g);
    });
    const ext = list.find((s) => Number(s.slot_no) === 0);
    if (ext && (ext.spool || toolheadState(ext))) {
      const g = SS.el("div", { class: "live-group" });
      g.append(SS.el("div", { class: "live-group-label" }, "External"));
      const row = SS.el("div", { class: "live-row" });
      row.append(tile(ext, "Holder"));
      g.append(row);
      box.append(g);
    }
    if (!box.childNodes.length) box.append(SS.el("div", { class: "live-none" }, "No CFS spools reported yet."));
  }

  function renderJob(p) {
    const el = $("live-job");
    el.textContent = "";
    const job = p && p.job;
    if (!p) return;
    const state = p.state || "offline";
    const names = { printing: "Printing", paused: "Paused", complete: "Finished", standby: "Ready",
      cancelled: "Cancelled", error: "Error", offline: "Offline" };
    el.append(SS.el("span", { class: "badge state-" + state }, names[state] || SS.cap(state)));
    if (job) {
      const pct = Math.max(0, Math.min(100, (Number(job.progress) || 0) * 100));
      el.append(SS.el("span", { class: "live-job-name", title: job.path || "" }, job.name || ""));
      el.append(SS.el("span", { class: "live-job-pct" }, Math.floor(pct) + "%"));
      if (state === "printing" && job.time_left !== null && job.time_left !== undefined) {
        el.append(SS.el("span", { class: "live-job-left" }, "~" + SS.duration(job.time_left) + " left"));
      }
      const bar = SS.el("span", { class: "live-job-bar" });
      const fill = SS.el("span", {});
      fill.style.width = pct.toFixed(1) + "%";
      bar.append(fill);
      el.append(bar);
    }
  }

  let busy = false;
  async function load() {
    if (busy) return;
    busy = true;
    try {
      const [slots, printer] = await Promise.all([SS.api("/api/slots"), SS.api("/api/printer").catch(() => null)]);
      renderSpools(slots);
      renderJob(printer);
    } catch (e) {
      const box = $("live-spools");
      box.textContent = "";
      box.append(SS.el("div", { class: "live-none" }, "Can't reach SpoolSync: " + e.message));
    } finally {
      busy = false;
    }
  }

  function connect() {
    let debounce = null;
    try {
      const protocol = location.protocol === "https:" ? "wss://" : "ws://";
      const token = localStorage.getItem("spoolsync_token");
      const ws = new WebSocket(protocol + location.host + (token ? "/ws?token=" + encodeURIComponent(token) : "/ws"));
      ws.onmessage = (ev) => {
        if (ev.data === "hello" || SS.noteServerBuild(ev.data)) return;
        clearTimeout(debounce);
        debounce = setTimeout(load, 300);
      };
      ws.onclose = () => setTimeout(connect, 5000);
    } catch (e) {
      setTimeout(connect, 5000);
    }
  }

  // controls: hide/show the spools (remembered), full screen
  const toggle = $("live-toggle");
  function setHidden(hidden) {
    document.body.classList.toggle("live-hide-spools", hidden);
    toggle.textContent = hidden ? "Show spools" : "Hide spools";
    toggle.setAttribute("aria-pressed", hidden ? "false" : "true");
    try { localStorage.setItem("spoolsync_live_hide", hidden ? "1" : "0"); } catch (e) { /* private mode */ }
  }
  let hidden = false;
  try { hidden = localStorage.getItem("spoolsync_live_hide") === "1"; } catch (e) { /* private mode */ }
  setHidden(hidden);
  toggle.addEventListener("click", () => setHidden(!document.body.classList.contains("live-hide-spools")));

  const full = $("live-full");
  const canFull = !!(document.documentElement.requestFullscreen || document.documentElement.webkitRequestFullscreen);
  if (!canFull) full.hidden = true;
  full.addEventListener("click", () => {
    const d = document;
    if (d.fullscreenElement || d.webkitFullscreenElement) {
      (d.exitFullscreen || d.webkitExitFullscreen).call(d);
    } else {
      const el = d.documentElement;
      const r = (el.requestFullscreen || el.webkitRequestFullscreen).call(el);
      if (r && r.catch) r.catch(() => {});
    }
  });
  document.addEventListener("fullscreenchange", () => {
    full.textContent = document.fullscreenElement ? "✕ Exit full screen" : "⛶ Full screen";
  });

  load();
  connect();
  setInterval(() => { if (document.visibilityState === "visible") load(); }, 5000);
})();
