// 3D G-code preview (preview.html).
//   ?path=<file>  one file from the Files tab: layer + moves sliders to scrub through it.
//   ?live=1       the printer's current print: printed part solid, the rest as a ghost, the nozzle marked,
//                 following virtual_sdcard.file_position (/api/printer job) every 3 s. Moving a slider stops
//                 following until "Follow the print".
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
    if (live && lastJob) followJob(lastJob); else scrub();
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
    for (let i = 0; i < data.n; i += step) used.set(a[i * 2 + idx], true);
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
    view.setRange(end, live ? data.n : end);
    const pos = data.pos, b = (end - 1) * 6;
    view.setMarker(end < data.n || Number($("gv-moves").value) < 1000 ? [pos[b + 3], pos[b + 4], pos[b + 5]] : null);
    $("gv-layer-label").textContent = layerText(li);
  }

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
    view.setRange(end, data.n);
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
    } else if (printing || p.state === "complete") followJob(job);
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
