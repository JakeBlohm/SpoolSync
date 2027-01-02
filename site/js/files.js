(function () {
  const SS = window.SS;
  const $ = (id) => document.getElementById(id);
  let path = "";
  let listing = { dirs: [], files: [] };
  let printingFile = "";
  let moveItem = null;     // {name, isDir}
  let moveDest = "";
  let printPath = null;

  const join = (...parts) => parts.filter(Boolean).join("/");
  const parent = (p) => (p.includes("/") ? p.slice(0, p.lastIndexOf("/")) : "");
  const baseName = (p) => p.slice(p.lastIndexOf("/") + 1);
  // the thumbnail is cached for a day, so a re-uploaded file with the same name needs a new URL
  const thumbUrl = (full, f) => "/api/files/thumb?path=" + encodeURIComponent(full) + "&v=" + encodeURIComponent(String((f && f.modified) || "") + "-" + String((f && f.size) || ""));

  function readHash() {
    const h = decodeURIComponent(location.hash.replace(/^#/, ""));
    return h.replace(/^\/+|\/+$/g, "");
  }

  function go(p) {
    path = p;
    const hash = p ? "#" + encodeURI(p) : "";
    if (location.hash !== hash) history.pushState(null, "", location.pathname + hash);
    load();
  }

  async function run(fn) {
    try {
      await fn();
      await load();
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function load() {
    try {
      listing = await SS.api("/api/files?path=" + encodeURIComponent(path));
      SS.clearError();
      showKeep();
    } catch (err) {
      SS.showError(err.message);
      listing = { dirs: [], files: [] };
    }
    try {
      const p = await SS.api("/api/printer");
      printingFile = p && (p.state === "printing" || p.state === "paused") ? p.filename : "";
    } catch (e) {
      printingFile = "";
    }
    renderCrumbs();
    render();
  }

  // ---- breadcrumbs (also drop targets) ---------------------------------------------------
  function renderCrumbs() {
    const nav = $("crumbs");
    nav.textContent = "";
    const parts = path ? path.split("/") : [];
    const crumb = (label, target) => {
      const b = SS.el("button", { type: "button" }, label);
      b.addEventListener("click", () => go(target));
      dropTarget(b, target);
      return b;
    };
    if (!parts.length) nav.append(SS.el("span", { class: "here" }, "🏠 All files"));
    else nav.append(crumb("🏠 All files", ""));
    parts.forEach((part, i) => {
      nav.append(SS.el("span", { class: "sep" }, "›"));
      const target = parts.slice(0, i + 1).join("/");
      nav.append(i === parts.length - 1 ? SS.el("span", { class: "here" }, part) : crumb(part, target));
    });
  }

  // ---- keep the newest N on the printer ---------------------------------------------------
  function showKeep() {
    const keep = Number(listing.keep_on_printer || 0);
    if (document.activeElement !== $("keep-n")) $("keep-n").value = keep;
    const t = listing.last_tidy;
    let note = keep ? "The newest " + keep + " are kept on the printer, the rest on SpoolSync (☁) - checked every 10 min while idle."
      : "0 = everything on the printer (☁ files are put back).";
    if (listing.printer_offline) note = "Printer offline - showing what SpoolSync keeps.";
    else if (t && (t.archived || t.restored)) note += " Last tidy: " + t.archived + " moved off, " + t.restored + " put back.";
    $("keep-note").textContent = note;
  }

  async function saveKeep() {
    const n = Math.max(0, Math.round(Number($("keep-n").value) || 0));
    try {
      await SS.api("/api/files/keep", { method: "POST", body: { keep_on_printer: n } });
      await load();
      await tidyNow();  // apply it straight away (moves off or puts back)
    } catch (err) {
      SS.showError(err.message);
    }
  }

  // Pull now: the PC helper checks every ~3 s and sends its gcode folder at once.
  async function pullNow() {
    const b = $("btn-pull");
    b.disabled = true;
    b.textContent = "Pulling…";
    try {
      const st = await SS.api("/api/files/pull", { method: "POST" });
      if (!st.helper_online) {
        SS.showError("The PC helper hasn't checked in for a while - is the PC on and the SpoolSync Orca sync running? It will pull as soon as it's back.");
      }
      const until = Date.now() + 60000;
      let res = null;
      while (Date.now() < until) {
        await new Promise((r) => setTimeout(r, 1500));
        const now = await SS.api("/api/files/pull");
        if (now.done >= st.request) {
          res = now.result || {};
          break;
        }
      }
      if (!res) {
        if (st.helper_online) SS.showError("The PC helper didn't answer within a minute - it will still pull when it can.");
      } else {
        const bits = [];
        bits.push(res.uploaded ? res.uploaded + " file" + (res.uploaded === 1 ? "" : "s") + " pulled from the PC" : "Nothing new on the PC");
        if (res.removed) bits.push(res.removed + " moved or deleted there, removed here");
        const gone = res.gone || [];
        if (gone.length) {
          const s = gone.length === 1 ? "" : "s";
          const list = gone.slice(0, 15).join("\n") + (gone.length > 15 ? "\n… and " + (gone.length - 15) + " more" : "");
          if (window.confirm(gone.length + " file" + s + " no longer on the PC. Delete " + (s ? "them" : "it") + " here too?\n\n" + list)) {
            let n = 0;
            for (const p of gone) {
              try {
                await SS.api("/api/files?path=" + encodeURIComponent(p), { method: "DELETE" });
                n += 1;
              } catch (err) {
                res.failed = (res.failed || 0) + 1;
                res.errors = [...(res.errors || []), p + ": " + err.message];
              }
            }
            bits.push(n + " deleted here");
          } else {
            bits.push(gone.length + " kept here");
          }
        }
        if (res.failed) bits.push(res.failed + " failed: " + ((res.errors || [])[0] || "see orca-sync.log on the PC"));
        (res.failed ? SS.showError : SS.showInfo)(bits.join(" · "));
        await load();
      }
    } catch (err) {
      SS.showError(err.message);
    }
    b.disabled = false;
    b.textContent = "⇩ Pull now";
  }

  async function tidyNow() {
    const b = $("keep-tidy");
    b.disabled = true;
    b.textContent = "Tidying…";
    try {
      const r = await SS.api("/api/files/tidy", { method: "POST" });
      const did = [];
      if (r.archived) did.push(r.archived + " moved to SpoolSync (" + SS.bytes(r.freed_bytes) + " freed)");
      if (r.restored) did.push(r.restored + " put back on the printer");
      SS.showInfo((did.length ? did.join(", ") + "." : "Nothing to change - the printer has the newest " + r.kept + ".") +
        (r.failed ? " " + r.failed + " failed: " + r.errors[0] : ""));
    } catch (err) {
      SS.showError(err.message);
    }
    b.disabled = false;
    b.textContent = "Tidy now";
    load();
  }

  // ---- table -----------------------------------------------------------------------------
  function render() {
    const q = $("file-q").value.trim().toLowerCase();
    const match = (n) => !q || n.toLowerCase().includes(q);
    const tbody = $("files-tbody");
    tbody.textContent = "";
    const dirs = (listing.dirs || []).filter((d) => match(d.name));
    const files = (listing.files || []).filter((f) => match(f.name));
    if (path) {
      const up = SS.el("tr", { class: "folder" });
      up.append(SS.el("td", { class: "f-icon" }, SS.el("div", { class: "file-thumb" }, "↰")), SS.el("td", { colspan: "4", class: "f-name" }, ".. (up)"));
      up.addEventListener("click", () => go(parent(path)));
      dropTarget(up, parent(path));
      tbody.append(up);
    }
    dirs.forEach((d) => tbody.append(dirRow(d)));
    files.forEach((f) => tbody.append(fileRow(f)));
    if (!dirs.length && !files.length) {
      tbody.append(SS.el("tr", {}, SS.el("td", { colspan: "5", class: "empty-state" }, q ? "Nothing matches" : "This folder is empty - drop files here to upload")));
    }
  }

  function when(ts) {
    if (!ts) return "";
    const d = new Date(Number(ts) * 1000);
    const today = new Date();
    const time = d.toTimeString().slice(0, 5);
    if (d.toDateString() === today.toDateString()) return "Today " + time;
    return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: d.getFullYear() === today.getFullYear() ? undefined : "numeric" }) + " " + time;
  }

  function btn(text, fn, cls) {
    return SS.el("button", {
      class: "btn small" + (cls ? " " + cls : ""), type: "button",
      onclick: (e) => { e.stopPropagation(); fn(); },
    }, text);
  }

  function dirRow(d) {
    const full = join(path, d.name);
    const tr = SS.el("tr", { class: "folder", draggable: "true" });
    const name = SS.el("td", { class: "f-name" }, d.name);
    name.addEventListener("click", () => go(full));
    const actions = SS.el("div", { class: "btn-group" });
    actions.append(btn("Open", () => go(full)), btn("Rename / move", () => openMove(d.name, true)), btn("Delete", () => removeItem(d.name, true), "danger"));
    if (d.archived_only) name.append(" ", SS.el("span", { class: "offprinter", title: "Only on SpoolSync - not on the printer" }, "☁"));
    tr.append(SS.el("td", { class: "f-icon" }, SS.el("div", { class: "file-thumb" }, "📁")), name,
      SS.el("td", { class: "f-size meta" }, ""), SS.el("td", { class: "f-date meta" }, when(d.modified)), SS.el("td", { class: "actions" }, actions));
    tr.addEventListener("dblclick", () => go(full));
    dragSource(tr, full);
    dropTarget(tr, full);
    return tr;
  }

  // load a thumbnail once its row scrolls into view (a long folder doesn't fetch them all)
  const thumbWatch = "IntersectionObserver" in window ? new IntersectionObserver((entries) => {
    entries.forEach((e) => {
      if (!e.isIntersecting) return;
      thumbWatch.unobserve(e.target);
      const go = e.target._onVisible;
      e.target._onVisible = null;
      if (go) go();
    });
  }, { rootMargin: "200px" }) : null;

  function whenVisible(el, fn) {
    if (!thumbWatch) return fn();
    el._onVisible = fn;
    thumbWatch.observe(el);
  }

  function fileRow(f) {
    const full = join(path, f.name);
    const isPrinting = printingFile && printingFile === full;
    const tr = SS.el("tr", { draggable: "true", class: isPrinting ? "printing-now" : "" });
    const thumb = SS.el("div", { class: "file-thumb" }, "🧊");
    // gcode files carry their own picture: ask even if the printer's list says there's none
    if (f.has_thumbnail || /\.(gcode|gco|g)$/i.test(f.name)) {
      const url = thumbUrl(full, f);
      // (a detached <img loading="lazy"> never loads, which is why every icon stayed a cube)
      whenVisible(thumb, () => {
        const img = new Image();
        img.onload = () => {
          thumb.textContent = "";
          thumb.style.backgroundImage = `url("${url}")`;
          thumb.classList.add("zoomable");
          thumb.title = "Click to enlarge";
          thumb.addEventListener("click", (e) => { e.stopPropagation(); openThumb(url, f.name); });
        };
        img.src = url;
      });
    }
    const name = SS.el("td", {});
    const title = SS.el("div", { class: "f-name" }, f.name);
    if (f.on_printer === false) {
      title.append(" ", SS.el("span", { class: "offprinter", title: "Not on the printer - kept on SpoolSync to save the printer's storage. Print puts it back on the printer first." }, "☁"));
      tr.classList.add("off-printer");
    }
    name.append(title);
    const bits = [];
    if (f.estimated_time) bits.push("⏱ " + SS.duration(f.estimated_time));
    if (f.filament_weight) bits.push(Math.round(f.filament_weight) + " g");
    const cols = f.used_colours || [];
    if (cols.length > 1) bits.push(cols.length + " colours");
    if (f.layer_height) bits.push(f.layer_height + " mm layers");
    if (f.on_printer === false) bits.push("on SpoolSync only");
    if (bits.length || cols.length) {
      const line = SS.el("div", { class: "meta f-details" });
      const dots = SS.el("span", { class: "f-dots", title: "Click to see which filament each colour was sliced for" });
      if (cols.length) {
        dots.setAttribute("role", "button");
        dots.tabIndex = 0;
        const open = (e) => { e.stopPropagation(); openColours(full, f); };
        dots.addEventListener("click", open);
        dots.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(e); } });
      }
      line.append(dots);
      cols.slice(0, 16).forEach((c, i) => {
        const dot = SS.el("span", { class: "f-dot", title: quickName((f.used_names || [])[i], (f.used_types || [])[i], c) });
        dot.style.cssText = "display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:3px;" +
          "border:1px solid var(--border);vertical-align:middle;background:" + (/^#[0-9A-F]{6}$/i.test(c) ? c : "#888");
        dots.append(dot);
      });
      if (cols.length) line.append(" ");
      line.append(bits.join(" · "));
      name.append(line);
    }

    const actions = SS.el("div", { class: "btn-group" });
    const printBtn = btn("Print", () => openPrint(full, f), "primary");
    if (listing.printing) {
      printBtn.disabled = true;
      printBtn.title = "The printer is busy";
    }
    actions.append(printBtn);
    if (/\.(gcode|gco|g)$/i.test(f.name)) {
      const v = (f.modified || "") + "-" + (f.size || "");
      actions.append(SS.el("a", { class: "btn small", href: "/preview.html?path=" + encodeURIComponent(full) + "&v=" + encodeURIComponent(v),
        title: "3D preview of the toolpaths in their filament colours" }, "3D"));
    }
    actions.append(
      btn("Rename / move", () => openMove(f.name, false)),
      btn("⬇", () => download(full)),
      btn("Delete", () => removeItem(f.name, false), "danger")
    );
    tr.append(SS.el("td", { class: "f-icon" }, thumb), name, SS.el("td", { class: "f-size meta mono" }, SS.bytes(f.size)),
      SS.el("td", { class: "f-date meta" }, when(f.modified)), SS.el("td", { class: "actions" }, actions));
    dragSource(tr, full);
    return tr;
  }

  // "SS - Black PLA Matte · ELEGOO" + PLA -> "Matte Black\nPLA" (hover on a colour dot)
  function quickName(name, type, colour) {
    type = (type || "").trim();
    let n = String(name || "").replace(/^SS\s*-\s*/i, "").replace(/\s*[·@].*$/, "").trim();
    if (!n) return [colour, type].filter(Boolean).join("\n");
    const words = n.split(/\s+/);
    const at = type ? words.findIndex((w) => w.toUpperCase() === type.toUpperCase() || w.toUpperCase().startsWith(type.toUpperCase())) : -1;
    if (at >= 0) {
      const colourWords = words.slice(0, at), finish = words.slice(at + 1);
      n = finish.concat(colourWords).join(" ") || colour;
    }
    return [n, type].filter(Boolean).join("\n");
  }

  // ---- a file's picture, full size, and the filaments its colours were sliced for -------------
  function openThumb(url, name) {
    $("thumb-big").src = url;
    $("thumb-name").textContent = name;
    $("dlg-thumb").showModal();
  }

  async function openColours(full, f) {
    const list = $("colours-list");
    $("colours-title").textContent = f.name;
    list.replaceChildren(SS.el("div", { class: "meta" }, "Reading the file…"));
    $("dlg-colours").showModal();
    let info = null;
    try {
      info = await SS.api("/api/files/print-check?path=" + encodeURIComponent(full));
    } catch (e) {
      info = null;
    }
    list.replaceChildren();
    const rows = (info && info.filaments) || [];
    if (!rows.length) {
      // fall back to what the listing knows: colours and types only
      (f.used_colours || []).forEach((c, i) => rows.push({ index: i, colour: c, type: (f.used_types || [])[i] || "", name: "" }));
    }
    const slots = {};
    ((info && info.slots) || []).forEach((s) => { slots[s.slot_no] = s; });
    rows.forEach((r) => {
      const item = SS.el("div", { class: "colour-row" });
      const sw = SS.el("span", { class: "ps-dot" });
      sw.style.background = /^#[0-9A-F]{6}$/i.test(r.colour || "") ? r.colour : "#888";
      const text = SS.el("div", {});
      text.append(SS.el("div", { class: "type-main" }, r.name || ((r.type || "Filament") + " " + (r.colour || ""))));
      const meta = [(r.index + 1) + ". filament", r.type, r.colour];
      if (r.grams != null) meta.push(r.grams + " g");
      text.append(SS.el("div", { class: "meta" }, meta.filter(Boolean).join(" · ")));
      const s = slots[r.slot_no];
      if (s) {
        const now = s.spool ? s.spool.label : [s.type, s.vendor].filter(Boolean).join(" ") || "nothing known";
        text.append(SS.el("div", { class: "meta" }, "Would print from " + s.label + ": " + now + (r.match ? " ✓" : " ⚠ colour differs")));
      }
      item.append(sw, text);
      list.append(item);
    });
    if (!rows.length) list.append(SS.el("div", { class: "meta" }, "This file doesn't list its filaments."));
  }

  // ---- drag & drop: move items onto folders / breadcrumbs ---------------------------------
  let dragging = null;

  function dragSource(el, full) {
    el.addEventListener("dragstart", (e) => {
      dragging = full;
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", full);
    });
    el.addEventListener("dragend", () => (dragging = null));
  }

  function dropTarget(el, folder) {
    el.addEventListener("dragover", (e) => {
      if (!dragging || dragging === folder || folder.startsWith(dragging + "/") || parent(dragging) === folder) return;
      e.preventDefault();
      el.classList.add("drop");
    });
    el.addEventListener("dragleave", () => el.classList.remove("drop"));
    el.addEventListener("drop", (e) => {
      el.classList.remove("drop");
      if (!dragging) return;
      e.preventDefault();
      e.stopPropagation();
      const src = dragging;
      dragging = null;
      run(() => SS.api("/api/files/move", { method: "POST", body: { source: src, dest: join(folder, baseName(src)) } }));
    });
  }

  // ---- upload (button + drop files from the computer) ------------------------------------
  function uploadFiles(fileList) {
    const files = [...fileList];
    if (!files.length) return;
    const target = path;
    const box = $("uploads");
    let pending = files.length;
    files.forEach((file) => {
      const rowEl = SS.el("div", { class: "upload-row" });
      const bar = SS.el("div", { class: "bar accent" });
      const fill = SS.el("span", {});
      fill.style.width = "0%";
      bar.append(fill);
      const pct = SS.el("span", { class: "meta mono" }, "0%");
      rowEl.append(SS.el("span", {}, file.name + " (" + SS.bytes(file.size) + ")"), bar, pct);
      box.append(rowEl);

      const form = new FormData();
      form.append("path", target);
      form.append("file", file, file.name);
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/files/upload");
      const token = localStorage.getItem("spoolsync_token");
      if (token) xhr.setRequestHeader("Authorization", "Bearer " + token);
      xhr.upload.onprogress = (e) => {
        if (!e.lengthComputable) return;
        const p = Math.round((e.loaded / e.total) * 100);
        fill.style.width = p + "%";
        pct.textContent = p < 100 ? p + "%" : "saving…";
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          pct.textContent = "✓";
          setTimeout(() => rowEl.remove(), 2500);
        } else {
          let msg = "HTTP " + xhr.status;
          try {
            msg = JSON.parse(xhr.responseText).detail || msg;
          } catch (e) { /* keep */ }
          pct.textContent = "failed";
          SS.showError(file.name + ": " + msg);
        }
        pending -= 1;
        if (!pending && target === path) load();
      };
      xhr.onerror = () => {
        pct.textContent = "failed";
        SS.showError(file.name + ": upload failed");
        pending -= 1;
      };
      xhr.send(form);
    });
  }

  function bindDropzone() {
    const zone = $("dropzone");
    let depth = 0;
    const hasFiles = (e) => e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files");
    document.addEventListener("dragenter", (e) => {
      if (!hasFiles(e)) return;
      depth += 1;
      zone.classList.add("over");
    });
    document.addEventListener("dragleave", (e) => {
      if (!hasFiles(e)) return;
      depth = Math.max(0, depth - 1);
      if (!depth) zone.classList.remove("over");
    });
    document.addEventListener("dragover", (e) => {
      if (hasFiles(e)) e.preventDefault();
    });
    document.addEventListener("drop", (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth = 0;
      zone.classList.remove("over");
      uploadFiles(e.dataTransfer.files);
    });
  }

  // ---- folder / rename / move / delete / download ----------------------------------------
  function newFolder() {
    const name = window.prompt("New folder name");
    if (!name || !name.trim()) return;
    run(() => SS.api("/api/files/folder", { method: "POST", body: { path: join(path, name.trim()) } }));
  }

  function removeItem(name, isDir) {
    const full = join(path, name);
    const msg = isDir ? "Delete the folder " + name + " and everything in it?" : "Delete " + name + "?";
    if (!window.confirm(msg)) return;
    run(() => SS.api("/api/files?path=" + encodeURIComponent(full) + (isDir ? "&dir=1" : ""), { method: "DELETE" }));
  }

  async function download(full) {
    try {
      const headers = {};
      const token = localStorage.getItem("spoolsync_token");
      if (token) headers.Authorization = "Bearer " + token;
      const res = await fetch("/api/files/download?path=" + encodeURIComponent(full), { headers });
      if (!res.ok) throw new Error("Download failed (HTTP " + res.status + ")");
      const blob = await res.blob();
      const a = SS.el("a", { href: URL.createObjectURL(blob), download: baseName(full) });
      document.body.append(a);
      a.click();
      setTimeout(() => {
        URL.revokeObjectURL(a.href);
        a.remove();
      }, 1000);
    } catch (err) {
      SS.showError(err.message);
    }
  }

  async function openMove(name, isDir) {
    moveItem = { name, isDir, from: join(path, name) };
    moveDest = path;
    $("move-title").textContent = (isDir ? "Folder: " : "File: ") + name;
    $("move-name").value = name;
    await renderFolderPick();
    $("dlg-move").showModal();
    const input = $("move-name");
    const dot = isDir ? -1 : name.lastIndexOf(".");
    input.focus();
    input.setSelectionRange(0, dot > 0 ? dot : name.length);
  }

  async function renderFolderPick() {
    $("move-dest-label").textContent = moveDest || "All files";
    const box = $("folder-pick");
    box.textContent = "";
    let sub = [];
    try {
      sub = (await SS.api("/api/files?path=" + encodeURIComponent(moveDest))).dirs || [];
    } catch (err) {
      SS.showError(err.message);
    }
    const item = (label, target, on) => {
      const b = SS.el("button", { type: "button", class: on ? "on" : "" }, label);
      b.addEventListener("click", () => {
        moveDest = target;
        renderFolderPick();
      });
      box.append(b);
    };
    if (moveDest) item("↰ Up to " + (parent(moveDest) || "All files"), parent(moveDest));
    item("✓ " + (moveDest ? moveDest.split("/").pop() : "All files") + " (here)", moveDest, true);
    sub.forEach((d) => {
      const target = join(moveDest, d.name);
      if (moveItem.isDir && (target === moveItem.from || target.startsWith(moveItem.from + "/"))) return;
      item("📁 " + d.name, target);
    });
  }

  async function submitMove(event) {
    event.preventDefault();
    const name = $("move-name").value.trim();
    if (!name) return;
    const dest = join(moveDest, name);
    if (dest === moveItem.from) {
      $("dlg-move").close();
      return;
    }
    $("dlg-move").close();
    run(() => SS.api("/api/files/move", { method: "POST", body: { source: moveItem.from, dest } }));
  }

  // ---- print -----------------------------------------------------------------------------
  function openPrint(full, f) {
    printPath = full;
    $("print-name").textContent = f.name;
    const bits = [SS.bytes(f.size)];
    if (f.estimated_time) bits.push("about " + SS.duration(f.estimated_time));
    if (f.filament_weight) {
      // a tiny test print can be under 1 g: show a decimal rather than "0 g"
      const g = f.filament_weight < 10 ? Math.round(f.filament_weight * 10) / 10 : Math.round(f.filament_weight);
      bits.push(g + " g filament");
    }
    if ((f.used_colours || []).length > 1) bits.push(f.used_colours.length + " colours");
    if (f.on_printer === false) bits.push("☁ copied back to the printer first");
    $("print-info").textContent = bits.join(" · ");
    const thumb = $("print-thumb");
    thumb.style.backgroundImage = "";
    thumb.textContent = "🖨";
    if (f.has_thumbnail) {
      thumb.textContent = "";
      thumb.style.backgroundImage = `url("${thumbUrl(full, f)}")`;
    }
    printChoice = {};
    const box = $("print-spools");
    box.hidden = true;
    while (box.firstChild) box.removeChild(box.firstChild);
    $("dlg-print").showModal();
    loadPrintSpools(full);
  }

  // The file's own filaments next to what's loaded in the CFS (as the K2 reports it): each
  // colour gets the slot that matches; change any before printing.
  let printChoice = {};

  function swatchDot(hex) {
    const d = SS.el("span", { class: "ps-dot" });
    if (/^#[0-9a-fA-F]{6}$/.test(hex || "")) d.style.background = hex;
    return d;
  }

  async function loadPrintSpools(full) {
    let info;
    try {
      info = await SS.api("/api/files/print-check?path=" + encodeURIComponent(full));
    } catch (e) {
      return;
    }
    if (printPath !== full || !info || !(info.filaments || []).length || !(info.slots || []).length) return;
    const box = $("print-spools");
    const table = SS.el("div", { class: "ps-table" });
    table.append(SS.el("div", { class: "ps-head meta" }, "In the file"), SS.el("div", { class: "ps-head meta" }, "CFS slot (loaded)"),
      SS.el("div", { class: "ps-head meta" }, ""));
    const bySlot = new Map(info.slots.map((s) => [s.slot_no, s]));
    // "1B · White PETG Matte · Sunlu #124": the spool's own name when SpoolSync knows it
    const slotText = (s) => {
      if (s.spool && s.spool.label) return s.label + " · " + s.spool.label + " #" + s.spool.id;
      const what = [s.vendor, s.type].filter(Boolean).join(" ");
      return s.label + " · " + (what || "empty");
    };
    const close = (a, b) => {
      const p = (h) => [1, 3, 5].map((i) => parseInt(h.substr(i, 2), 16));
      if (!/^#[0-9a-fA-F]{6}$/.test(a || "") || !/^#[0-9a-fA-F]{6}$/.test(b || "")) return false;
      const [x, y] = [p(a), p(b)];
      return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]) <= 40;
    };
    info.filaments.forEach((f) => {
      const want = SS.el("div", { class: "ps-file" });
      const label = [f.name && f.name.startsWith("SS - ") ? f.name.slice(5) : f.type, f.grams != null ? f.grams + " g" : ""].filter(Boolean).join(" · ");
      want.append(swatchDot(f.colour), SS.el("span", { class: "ps-name", title: f.name || label }, (f.index + 1) + ". " + label));
      const select = SS.el("select", { "aria-label": "CFS slot for filament " + (f.index + 1) });
      info.slots.forEach((s) => select.append(SS.el("option", { value: String(s.slot_no) }, slotText(s))));
      select.value = String(f.slot_no);
      const loaded = SS.el("div", { class: "ps-loaded" });
      const show = () => {
        const s = bySlot.get(Number(select.value));
        printChoice[f.index] = Number(select.value);
        while (loaded.firstChild) loaded.removeChild(loaded.firstChild);
        const ok = s && close(f.colour, s.colour_hex);
        loaded.append(swatchDot(s ? s.colour_hex : ""), SS.el("span", { class: ok ? "ps-ok" : "ps-warn" }, ok ? "✓" : "⚠ colour differs"));
      };
      select.addEventListener("change", show);
      show();
      table.append(want, select, loaded);
    });
    box.append(SS.el("div", { class: "meta" }, info.source === "printer"
      ? "Matched to what the K2 reports in the CFS:" : "Matched to SpoolSync's CFS slots (the K2 didn't answer):"), table);
    box.hidden = false;
  }

  async function startPrint() {
    $("dlg-print").close();
    try {
      await SS.api("/api/files/print", { method: "POST", body: { path: printPath, slots: printChoice } });
      await load();
      SS.showInfo("Print started: " + baseName(printPath) + " - follow it on the Dashboard.");
    } catch (err) {
      SS.showError(err.message);
    }
  }

  function bind() {
    $("btn-refresh").addEventListener("click", load);
    $("keep-save").addEventListener("click", saveKeep);
    $("keep-n").addEventListener("keydown", (e) => { if (e.key === "Enter") saveKeep(); });
    $("keep-tidy").addEventListener("click", tidyNow);
    $("btn-pull").addEventListener("click", pullNow);
    $("btn-folder").addEventListener("click", newFolder);
    $("upload-input").addEventListener("change", (e) => {
      uploadFiles(e.target.files);
      e.target.value = "";
    });
    $("file-q").addEventListener("input", render);
    $("move-cancel").addEventListener("click", () => $("dlg-move").close());
    $("thumb-close").addEventListener("click", () => $("dlg-thumb").close());
    $("colours-close").addEventListener("click", () => $("dlg-colours").close());
    $("dlg-thumb").addEventListener("click", (e) => { if (e.target === $("dlg-thumb")) $("dlg-thumb").close(); });
    $("form-move").addEventListener("submit", submitMove);
    $("print-cancel").addEventListener("click", () => $("dlg-print").close());
    $("print-go").addEventListener("click", startPrint);
    window.addEventListener("popstate", () => {
      path = readHash();
      load();
    });
    bindDropzone();
  }

  bind();
  path = readHash();
  load();
})();
