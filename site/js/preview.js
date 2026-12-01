// 3D G-code preview (preview.html).
//   ?path=<file>  one file from the Files tab: layer + moves sliders to scrub through it.
//   ?live=1       the printer's current print: printed part solid, the rest as a ghost, the nozzle marked,
//                 following virtual_sdcard.file_position (/api/printer job) every 3 s. Moving a slider stops
//                 following until "Follow the print".
// Parts: files sliced with OrcaSlicer's "Label objects" list their parts (tap one in 3D or in the Parts panel to
// highlight it). During a print the panel can skip a part (Klipper exclude_object via /api/print/exclude).
(function () {
  const $ = (id) => document.getElementById(id);
  const P = window.GcodeParser;
  const params = new URLSearchParams(location.search);
  const live = params.get("live") === "1";
  let path = params.get("path") || "";

  let view = null;
  let data = null;
  let following = live;
  let loadedKey = "";
  let lastJob = null;

  function status(text, pct, error) {
    const box = $("gv-status");
    if (text === null) { box.hidden = true; return; }
    box.hidden = false;
    box.classList.toggle("error", !!error);
    $("gv-status-text").textContent = text;
    $("gv-load-fill").style.width = (pct || 0).toFixed(1) + "%";
  }

  function baseName(p) {
    return (p || "").split("/").pop().replace(/\.(gcode|gco|g)$/i, "");
  }

  if (live) {
    $("gv-back").href = "/";
    $("gv-back").textContent = "← Dashboard";
  } else if (path.includes("/")) {
    $("gv-back").href = "/files.html#" + encodeURIComponent(path.slice(0, path.lastIndexOf("/")));
  }

  try {
    view = window.GcodeView($("gv-canvas"));
    window.__gcodeView = view; // for tools/ui_flows.py and debugging
  } catch (e) {
    status(e.message || String(e), 0, true);
    return;
  }

  // ---- loading ------------------------------------------------------------------------------------
  function load(filePath, version) {
    const key = filePath + "|" + (version || "");
    if (key === loadedKey) return;
    loadedKey = key;
    data = null;
    view.setData(null);
    $("gv-bottom").hidden = true;
    $("gv-legend").textContent = "";
    $("gv-name").textContent = baseName(filePath);
    $("gv-name").title = filePath;
    $("gv-sub").textContent = "";
    document.title = "SpoolSync - 3D - " + baseName(filePath);
    if (/\.(3mf|bgcode)$/i.test(filePath)) {
      status("Only plain .gcode files can be previewed.", 0, true);
      return;
    }
    status("Downloading…", 0);
    const url = "/api/files/gcode?path=" + encodeURIComponent(filePath) + (version ? "&v=" + encodeURIComponent(version) : "");
    let token = null;
    try { token = localStorage.getItem("spoolsync_token"); } catch (e) { /* private mode */ }
    const worker = new Worker("/js/gcode_worker.js");
    worker.onmessage = (ev) => {
      if (loadedKey !== key) { worker.terminate(); return; }
      const m = ev.data;
      if (m.type === "progress") {
        const mb = (n) => (n / 1048576).toFixed(1);
        status("Reading " + mb(m.loaded) + (m.total ? " / " + mb(m.total) : "") + " MB…", m.total ? (100 * m.loaded) / m.total : 30);
      } else if (m.type === "done") {
        worker.terminate();
        ready(m.data);
      } else if (m.type === "error") {
        worker.terminate();
        status("Couldn't load the file: " + m.message, 0, true);
      }
    };
    worker.onerror = (e) => status("Couldn't read the file: " + (e.message || "error"), 0, true);
    worker.postMessage({ url, token });
  }

  function ready(d) {
    data = d;
    if (!d.n) {
      status("No printing moves found in this file.", 0, true);
      return;
    }
    status(null);
    view.setData(d);
    const layers = d.layerStart.length - 1;
    const layer = $("gv-layer");
    layer.max = String(layers);
    layer.value = String(layers);
    $("gv-moves").value = "1000";
    $("gv-bottom").hidden = false;
    const mm = (v) => Math.round(v);
    const b = d.bounds;
    $("gv-sub").textContent = layers + " layers · " + mm(b.max[0] - b.min[0]) + " × " + mm(b.max[1] - b.min[1]) + " × " +
      (b.max[2]).toFixed(1) + " mm";
    legend();
    parts.selected = 0;
    renderParts();
    if (live && lastJob) followJob(lastJob); else scrub();
    if (live) pollParts();
  }

  // ---- parts (labelled objects; skip one mid-print) -----------------------------------------------
  const parts = { printer: null, selected: 0, open: false, busy: false };

  function partName(name) {
    const m = /^(.*?)_id_(\d+)_copy_(\d+)$/i.exec(name || "");
    if (!m) return name || "";
    return m[1].replace(/_/g, " ") + (Number(m[3]) > 0 ? " (copy " + (Number(m[3]) + 1) + ")" : "");
  }

  function fileParts() {
    return data && data.objects ? data.objects.slice(1).map((o, i) => ({ idx: i + 1, name: o.name })) : [];
  }

  // Parts to list: the printer's during a print (they're what can be skipped), else the file's labels.
  function partRows() {
    const file = fileParts();
    const byName = new Map(file.map((p) => [p.name.toUpperCase(), p.idx]));
    const pr = parts.printer;
    if (live && pr && pr.supported && pr.objects.length) {
      // Klipper upper-cases names: show the file's spelling, send the printer's
      return pr.objects.map((o) => {
        const idx = byName.get(o.name.toUpperCase()) || 0;
        return { idx, name: o.name, label: idx ? data.objects[idx].name : o.name, excluded: o.excluded, current: o.current };
      });
    }
    return file.map((p) => ({ idx: p.idx, name: p.name, label: p.name, excluded: false, current: false }));
  }

  function canSkip() {
    const pr = parts.printer;
    return !!(live && pr && pr.supported && (pr.state === "printing" || pr.state === "paused") && pr.objects.length > 0);
  }

  function renderParts() {
    const rows = partRows();
    const pr = parts.printer;
    const btn = $("gv-parts-btn");
    btn.hidden = !data || (!rows.length && !(live && pr && pr.state === "printing"));
    btn.textContent = rows.length ? "Parts (" + rows.length + ")" : "Parts";
    btn.setAttribute("aria-expanded", parts.open ? "true" : "false");
    $("gv-parts").hidden = !parts.open || btn.hidden;
    const excluded = rows.filter((r) => r.excluded && r.idx).map((r) => r.idx);
    view.setParts(excluded, parts.selected);
    const list = $("gv-parts-list");
    list.textContent = "";
    let note = "";
    if (!rows.length) {
      note = live && pr && !pr.supported ? pr.reason || "The printer can't skip parts."
        : "This file has no part labels. In OrcaSlicer turn on Print settings → Others → \"Label objects\" and \"Exclude objects\", then slice again.";
    } else if (!live) note = "Tap a part to find it. Skipping works during a print: open the 3D view from the Dashboard.";
    else if (pr && !pr.supported) note = pr.reason || "The printer can't skip parts.";
    else if (!canSkip()) note = "Skipping works while the print is running.";
    $("gv-parts-note").textContent = note;
    const left = rows.filter((r) => !r.excluded).length;
    rows.forEach((r) => {
      const row = SS.el("div", { class: "gv-part" + (r.idx && r.idx === parts.selected ? " sel" : "") + (r.excluded ? " skipped" : ""),
        title: r.name });
      row.append(SS.el("span", { class: "gv-part-name" }, partName(r.label)));
      if (r.current) row.append(SS.el("span", { class: "gv-part-state now" }, "printing"));
      if (r.excluded) row.append(SS.el("span", { class: "gv-part-state skipped" }, "skipped"));
      else if (canSkip() && left > 1) {
        const b = SS.el("button", { class: "btn small danger", type: "button" }, "Skip");
        b.addEventListener("click", (e) => { e.stopPropagation(); askSkip(r); });
        row.append(b);
      }
      row.addEventListener("click", () => { parts.selected = r.idx === parts.selected ? 0 : r.idx; renderParts(); });
      list.append(row);
    });
  }

  $("gv-parts-btn").addEventListener("click", () => { parts.open = !parts.open; renderParts(); });
  $("gv-parts-close").addEventListener("click", () => { parts.open = false; parts.selected = 0; renderParts(); });
  view.onPick((idx) => {
    if (!data || !data.objects || data.objects.length < 2) return;
    parts.selected = idx;
    if (idx) parts.open = true;
    renderParts();
    const sel = $("gv-parts-list").querySelector(".sel");
    if (sel && sel.scrollIntoView) sel.scrollIntoView({ block: "nearest" });
  });

  let skipping = null;
  function askSkip(row) {
    skipping = row;
    parts.selected = row.idx;
    renderParts();
    $("gv-skip-name").textContent = partName(row.label);
    $("gv-skip-dlg").showModal();
  }
  $("gv-skip-cancel").addEventListener("click", () => $("gv-skip-dlg").close());
  $("gv-skip-go").addEventListener("click", async () => {
    const row = skipping;
    const go = $("gv-skip-go");
    if (!row || go.disabled) return;
    go.disabled = true;
    let error = "";
    try {
      await SS.api("/api/print/exclude", { method: "POST", body: { name: row.name } });
    } catch (e) {
      error = e.message;
    }
    $("gv-skip-dlg").close();
    go.disabled = false;
    if (!error) parts.selected = 0; // so it shows red (skipped) rather than highlighted
    await pollParts();
    if (error) $("gv-parts-note").textContent = "Couldn't skip it: " + error;
  });

  async function pollParts() {
    if (!live || !data || parts.busy) return;
    parts.busy = true;
    try {
      parts.printer = await SS.api("/api/print/objects");
    } catch (e) {
      parts.printer = { supported: false, state: "", objects: [], reason: "Can't ask the printer about parts: " + e.message };
    } finally {
      parts.busy = false;
    }
    renderParts();
  }

  // ---- legend -------------------------------------------------------------------------------------
  let mode = "filament";
  function legend() {
    const box = $("gv-legend");
    box.textContent = "";
    if (!data) return;
    const used = new Map();
    const a = data.attr;
    const idx = mode === "filament" ? 0 : 1;
    // which tools / features occur (sampled, so huge files stay quick)
    const step = Math.max(1, Math.floor(data.n / 200000));
    for (let i = 0; i < data.n; i += step) used.set(a[i * 4 + idx], true);
    [...used.keys()].sort((x, y) => x - y).forEach((k) => {
      let colour, label;
      if (mode === "filament") {
        colour = data.colours[k] || "";
        const type = data.types[k] || "";
        label = "T" + k + (type ? " · " + type : "") + (colour ? " · " + (SS.colourName ? SS.colourName(colour) : colour) : "");
      } else {
        label = data.features[k] || "Other";
        colour = window.GcodeView.featureColour(label);
      }
      const row = SS.el("div", {});
      const dot = SS.el("span", { class: "dot" });
      dot.style.background = colour || "#888";
      row.append(dot, label);
      box.append(row);
    });
  }

  document.querySelectorAll("[data-mode]").forEach((btn) => btn.addEventListener("click", () => {
    mode = btn.dataset.mode;
    document.querySelectorAll("[data-mode]").forEach((b) => b.setAttribute("aria-pressed", b === btn ? "true" : "false"));
    view.setMode(mode);
    legend();
  }));
  document.querySelectorAll("[data-view]").forEach((btn) => btn.addEventListener("click", () => view.view(btn.dataset.view)));

  // ---- scrubbing ----------------------------------------------------------------------------------
  function layerText(layerIdx, extra) {
    const layers = data.layerStart.length - 1;
    return "Layer " + (layerIdx + 1) + " / " + layers + " · Z " + data.layerZ[layerIdx].toFixed(2) + " mm" + (extra || "");
  }

  function endOfMoves(layerIdx, frac) {
    const s = data.layerStart[layerIdx], e = data.layerStart[layerIdx + 1];
    return s + Math.round((e - s) * frac);
  }

  function scrub() {
    if (!data) return;
    const li = Number($("gv-layer").value) - 1;
    const end = Math.max(1, endOfMoves(li, Number($("gv-moves").value) / 1000));
    view.setRange(end, holo ? data.n : end);
    const pos = data.pos, b = (end - 1) * 6;
    view.setMarker(end < data.n || Number($("gv-moves").value) < 1000 ? [pos[b + 3], pos[b + 4], pos[b + 5]] : null);
    $("gv-layer-label").textContent = layerText(li);
  }

  // Hologram: the see-through rest of the print above the current point. Remembered per browser,
  // separately for the live view (on by default) and file previews (off by default).
  const holoKey = live ? "spoolsync_holo_live" : "spoolsync_holo_file";
  let holo = live;
  try {
    const saved = localStorage.getItem(holoKey);
    if (saved !== null) holo = saved === "1";
  } catch (e) { /* private mode */ }
  function showHolo() { $("gv-holo").setAttribute("aria-pressed", holo ? "true" : "false"); }
  showHolo();
  $("gv-holo").addEventListener("click", () => {
    holo = !holo;
    showHolo();
    try { localStorage.setItem(holoKey, holo ? "1" : "0"); } catch (e) { /* private mode */ }
    if (live && following && lastJob) followJob(lastJob); else scrub();
  });

  // Model only: hide the purge line, prime tower, skirt/brim and supports (remembered per browser).
  let modelOnly = false;
  try { modelOnly = localStorage.getItem("spoolsync_model_only") === "1"; } catch (e) { /* private mode */ }
  function showModelOnly() {
    $("gv-model").setAttribute("aria-pressed", modelOnly ? "true" : "false");
    view.setModelOnly(modelOnly);
  }
  showModelOnly();
  $("gv-model").addEventListener("click", () => {
    modelOnly = !modelOnly;
    try { localStorage.setItem("spoolsync_model_only", modelOnly ? "1" : "0"); } catch (e) { /* private mode */ }
    showModelOnly();
  });

  // The top bar wraps on a phone: keep the legend and the Parts panel just below it.
  const topBar = document.querySelector(".gv-top");
  function placeBelowTop() {
    const y = Math.round(topBar.getBoundingClientRect().height) + 4;
    $("gv-legend").style.top = y + "px";
    if (window.innerWidth > 600) $("gv-parts").style.top = y + "px";
  }
  placeBelowTop();
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(placeBelowTop).observe(topBar);
  window.addEventListener("resize", placeBelowTop);

  function detach() {
    if (live && following) {
      following = false;
      $("gv-follow").hidden = false;
    }
  }
  $("gv-layer").addEventListener("input", () => { detach(); $("gv-moves").value = "1000"; scrub(); });
  $("gv-moves").addEventListener("input", () => { detach(); scrub(); });
  $("gv-follow").addEventListener("click", () => {
    following = true;
    $("gv-follow").hidden = true;
    if (lastJob) followJob(lastJob);
  });

  // ---- live ---------------------------------------------------------------------------------------
  function followJob(job) {
    if (!data || !following) return;
    let offset = Number(job.file_position) || 0;
    if (!offset && job.progress) offset = Number(job.progress) * data.bytes;
    const seg = P.segmentAt(data.offs, data.n, offset);
    const end = seg + 1;
    view.setRange(end, holo ? data.n : end);
    const li = seg < 0 ? 0 : P.layerOf(data.layerStart, seg);
    $("gv-layer").value = String(li + 1);
    const s = data.layerStart[li], e = data.layerStart[li + 1];
    $("gv-moves").value = String(e > s ? Math.round((1000 * (end - s)) / (e - s)) : 1000);
    if (seg >= 0 && end < data.n) {
      const b = seg * 6;
      view.setMarker([data.pos[b + 3], data.pos[b + 4], data.pos[b + 5]]);
    } else view.setMarker(null);
    const pct = Math.floor(Math.max(0, Math.min(1, Number(job.progress) || 0)) * 100);
    $("gv-layer-label").textContent = layerText(li, " · " + pct + "%");
  }

  async function poll() {
    let p;
    try {
      p = await SS.api("/api/printer");
    } catch (e) {
      if (!data) status("Can't reach SpoolSync: " + e.message, 0, true);
      return;
    }
    const job = p && p.job;
    const printing = p && (p.state === "printing" || p.state === "paused");
    if (!job || !job.path) {
      lastJob = null;
      loadedKey = "";
      data = null;
      view.setData(null);
      $("gv-bottom").hidden = true;
      $("gv-legend").textContent = "";
      $("gv-name").textContent = "3D preview";
      $("gv-sub").textContent = "";
      parts.open = false;
      renderParts();
      status("No print running. Open a file from Files to preview it.", 0, true);
      return;
    }
    lastJob = job;
    $("gv-sub").dataset.state = p.state;
    if (loadedKey.split("|")[0] !== job.path) {
      let version = "";
      try {
        const meta = await SS.api("/api/files/meta?path=" + encodeURIComponent(job.path));
        if (meta && meta.modified) version = meta.modified + "-" + (meta.size || "");
      } catch (e) { /* not cached then */ }
      load(job.path, version);
    } else {
      if (printing || p.state === "complete") followJob(job);
      if (printing) pollParts();
    }
  }

  if (live) {
    poll();
    setInterval(() => { if (document.visibilityState === "visible") poll(); }, 3000);
  } else if (path) {
    load(path, params.get("v") || "");
  } else {
    status("No file chosen. Open a file from Files to preview it.", 0, true);
  }
})();
