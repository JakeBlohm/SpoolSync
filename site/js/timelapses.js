// Timelapses copied off the K2 (History page): grid of videos + a ▶ on each print row.
(function () {
  const SS = window.SS;
  const $ = (id) => document.getElementById(id);
  let items = [];
  let current = null;

  function nameOf(t) {
    const f = t.print_file ? t.print_file.split("/").pop().replace(/\.(gcode|bgcode|g)$/i, "") : "";
    return f || t.name;
  }

  function open(t) {
    current = t;
    $("tl-title").textContent = nameOf(t);
    $("tl-video").src = "/api/timelapses/" + t.id + "/video";
    $("tl-download").href = "/api/timelapses/" + t.id + "/video?download=1";
    $("tl-info").textContent = [t.recorded_at ? SS.date(t.recorded_at) : "", SS.bytes(t.size), t.print_file ? "" : "not matched to a print"]
      .filter(Boolean).join(" · ");
    $("tl-dialog").showModal();
  }

  function render(data) {
    items = data.items || [];
    const grid = $("tl-grid");
    grid.textContent = "";
    if (!data.enabled) {
      $("tl-note").textContent = "Only with the real printer.";
      $("tl-sync").hidden = true;
    } else {
      const last = data.last_sync;
      $("tl-note").textContent = items.length + " saved · copied off the printer every 5 min (then deleted there)" +
        (last && last.errors && last.errors.length ? " · last check: " + last.errors[0] : "");
    }
    if (!items.length) {
      grid.append(SS.el("p", { class: "meta" }, "No timelapses yet - they appear here a few minutes after a print with timelapse turned on finishes."));
    }
    items.forEach((t) => {
      const b = SS.el("button", { type: "button", class: "tl-item" });
      b.append(SS.el("span", { class: "tl-play" }, "▶"), SS.el("span", { class: "tl-name" }, nameOf(t)),
        SS.el("span", { class: "meta" }, (t.recorded_at ? SS.date(t.recorded_at) + " · " : "") + SS.bytes(t.size)));
      b.addEventListener("click", () => open(t));
      grid.append(b);
    });
    // ▶ on matching rows of the prints table (rows are in the same order as /api/prints)
    window.SSTimelapses = { byPrint: Object.fromEntries(items.filter((t) => t.print_id).map((t) => [t.print_id, t])), open };
    document.dispatchEvent(new Event("timelapses-ready"));
  }

  async function load() {
    try {
      render(await SS.api("/api/timelapses"));
    } catch (err) {
      SS.showError(err.message);
    }
  }

  $("tl-sync").addEventListener("click", async () => {
    const b = $("tl-sync");
    b.disabled = true;
    b.textContent = "Checking…";
    try {
      const r = await SS.api("/api/timelapses/sync", { method: "POST" });
      SS.showInfo(r.copied ? "Copied " + r.copied + " new timelapse(s)." : (r.errors && r.errors[0]) || "No new timelapses on the printer.");
    } catch (err) {
      SS.showError(err.message);
    }
    b.disabled = false;
    b.textContent = "Check printer now";
    load();
  });
  $("tl-close").addEventListener("click", () => $("tl-dialog").close());
  $("tl-dialog").addEventListener("close", () => {
    $("tl-video").pause();
    $("tl-video").removeAttribute("src");
    $("tl-video").load();
  });
  $("tl-delete").addEventListener("click", async () => {
    if (!current || !window.confirm("Delete this timelapse from SpoolSync?")) return;
    try {
      await SS.api("/api/timelapses/" + current.id, { method: "DELETE" });
      $("tl-dialog").close();
      load();
    } catch (err) {
      SS.showError(err.message);
    }
  });
  load();
})();
