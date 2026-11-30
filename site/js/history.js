(function () {
  "use strict";

  if (!window.SS) return;

  const SVG_NS = "http://www.w3.org/2000/svg";
  let prints = [];

  function $(id) {
    return document.getElementById(id);
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function formatUsageGrams(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "?";
    return String(Math.round(n * 10) / 10) + " g";
  }

  function spoolName(spool) {
    if (!spool) return "";
    return SS.spoolName(spool);
  }

  function ensurePrintsTable() {
    const app = $("app");
    if (!app) return;
    if (!$("prints-table")) {
      app.appendChild(SS.el("div", { class: "table-wrap", id: "prints-table" }));
    }
  }

  function ensureSpoolUsageCard() {
    const app = $("app");
    if (!app) return;

    let card = $("spool-usage-card");
    if (!card) {
      card = SS.el("section", { class: "card", id: "spool-usage-card" });
      app.appendChild(card);
    }

    let select = $("spool-select");
    if (!select) {
      select = SS.el("select", { id: "spool-select", "aria-label": "Spool" });
      card.appendChild(SS.el("label", { for: "spool-select" }, "Spool usage"));
      card.appendChild(select);
    }

    if (!$("chart-container")) {
      card.appendChild(SS.el("div", { id: "chart-container" }));
    }
  }

  function renderPrintsTable() {
    const target = $("prints-table");
    if (!target) return;

    let table = target.tagName === "TABLE" ? target : target.querySelector("table");
    if (!table) {
      table = document.createElement("table");
      target.appendChild(table);
    }
    clearNode(table);

    const thead = document.createElement("thead");
    thead.appendChild(
      SS.el(
        "tr",
        {},
        SS.el("th", {}, "Started"),
        SS.el("th", {}, "File"),
        SS.el("th", {}, "State"),
        SS.el("th", {}, "Usage"),
        SS.el("th", {}, "Notes")
      )
    );
    table.appendChild(thead);

    const tbody = document.createElement("tbody");

    if (!prints.length) {
      tbody.appendChild(SS.el("tr", {}, SS.el("td", { colspan: "5" }, "No prints yet")));
      table.appendChild(tbody);
      return;
    }

    for (const print of prints) {
      const usageItems = Array.isArray(print.usage) ? print.usage : [];
      const usageCell = SS.el("td");
      if (!usageItems.length) {
        usageCell.textContent = "—";
      } else {
        usageItems.forEach((item, index) => {
          if (index > 0) usageCell.appendChild(document.createTextNode(" "));
          usageCell.appendChild(
            SS.el("span", {}, `${item.label || "Spool"}: ${formatUsageGrams(item.grams)}`)
          );
        });
      }

      const notesCell = SS.el("td");
      if (print.estimated) {
        notesCell.appendChild(SS.el("span", { class: "badge" }, "estimated"));
      }
      if (print.purge_g) {
        if (notesCell.childNodes.length) notesCell.appendChild(document.createTextNode(" "));
        notesCell.appendChild(SS.el("span", { class: "meta", title: "Estimated purge at colour changes (included in the grams)" },
          "incl. ~" + formatUsageGrams(print.purge_g) + " purge"));
      }
      if (print.printer_used_g) {
        if (notesCell.childNodes.length) notesCell.appendChild(document.createTextNode(" "));
        notesCell.appendChild(SS.el("span", { class: "meta", title: "What the K2 itself counted as extruded (all colours; grams assume PLA)" },
          "K2 measured ~" + formatUsageGrams(print.printer_used_g)));
      }
      if (Number(print.usage_known) === 0) {
        if (notesCell.childNodes.length) notesCell.appendChild(document.createTextNode(" "));
        notesCell.appendChild(SS.el("span", { class: "warn" }, "grams unknown - weigh the spool"));
      }

      const fileCell = SS.el("td", { "data-print-id": String(print.id) }, print.filename || "");
      tbody.appendChild(
        SS.el(
          "tr",
          {},
          SS.el("td", {}, SS.date(print.started_at)),
          fileCell,
          SS.el("td", {}, SS.el("span", { class: "badge" }, print.state || "")),
          usageCell,
          notesCell
        )
      );
    }

    table.appendChild(tbody);
    addTimelapseButtons();
  }

  // ▶ next to prints that have a timelapse (timelapses.js fills window.SSTimelapses)
  function addTimelapseButtons() {
    const tl = window.SSTimelapses;
    if (!tl) return;
    document.querySelectorAll("td[data-print-id]").forEach((td) => {
      const t = tl.byPrint[td.dataset.printId];
      if (!t || td.querySelector(".tl-btn")) return;
      td.append(" ", SS.el("button", { class: "btn small tl-btn", type: "button", title: "Watch the timelapse",
        onclick: () => tl.open(t) }, "▶ Timelapse"));
    });
  }
  document.addEventListener("timelapses-ready", addTimelapseButtons);

  function renderChart(container, rows) {
    clearNode(container);

    const data = rows.slice(-20);
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 600 160");
    svg.setAttribute("width", "100%");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Spool usage");

    if (!data.length) {
      const text = document.createElementNS(SVG_NS, "text");
      text.setAttribute("x", "300");
      text.setAttribute("y", "80");
      text.setAttribute("text-anchor", "middle");
      text.setAttribute("font-size", "12");
      text.setAttribute("fill", "var(--muted)");
      text.textContent = "No usage yet";
      svg.appendChild(text);
      container.appendChild(svg);
      return;
    }

    const count = data.length;
    const maxAbs = Math.max(...data.map((row) => Math.abs(Number(row.grams) || 0))) || 1;
    const slotWidth = 600 / count;

    data.forEach((row, index) => {
      const grams = Number(row.grams) || 0;
      const height = (Math.abs(grams) / maxAbs) * 120;
      const x = index * slotWidth + 2;
      const width = slotWidth - 4;
      const y = 140 - height;

      const rect = document.createElementNS(SVG_NS, "rect");
      rect.setAttribute("x", String(x));
      rect.setAttribute("y", String(y));
      rect.setAttribute("width", String(Math.max(0, width)));
      rect.setAttribute("height", String(Math.max(0, height)));
      rect.setAttribute("fill", row.manual ? "var(--muted)" : "var(--accent)");
      svg.appendChild(rect);

      const label = document.createElementNS(SVG_NS, "text");
      label.setAttribute("x", String(x + width / 2));
      label.setAttribute("y", String(Math.max(12, y - 4)));
      label.setAttribute("text-anchor", "middle");
      label.setAttribute("font-size", "11");
      label.setAttribute("fill", "var(--text)");
      label.textContent = formatUsageGrams(grams);
      svg.appendChild(label);
    });

    container.appendChild(svg);
  }

  async function loadChart() {
    try {
      const select = $("spool-select");
      const container = $("chart-container");
      if (!select || !container) return;

      const id = select.value;
      if (!id) {
        clearNode(container);
        return;
      }

      const rows = await SS.api(`/api/spools/${id}/usage`);
      renderChart(container, Array.isArray(rows) ? rows : []);
    } catch (e) {
      SS.showError(e.message);
    }
  }

  async function populateSpoolSelect() {
    const select = $("spool-select");
    if (!select) return;

    const spools = await SS.api("/api/spools");
    const safeSpools = Array.isArray(spools) ? spools : [];
    clearNode(select);

    const usedIds = new Set();
    for (const print of prints) {
      const usage = Array.isArray(print.usage) ? print.usage : [];
      for (const item of usage) {
        if (item && item.spool_id !== null && item.spool_id !== undefined) {
          usedIds.add(String(item.spool_id));
        }
      }
    }

    let selectedId = null;
    for (const spool of safeSpools) {
      const id = String(spool.id);
      select.appendChild(SS.el("option", { value: id }, spoolName(spool)));
      if (selectedId === null && usedIds.has(id)) {
        selectedId = id;
      }
    }

    if (selectedId !== null) {
      select.value = selectedId;
    } else if (safeSpools.length > 0) {
      select.value = String(safeSpools[0].id);
    }

    select.addEventListener("change", loadChart);
    await loadChart();
  }

  async function load() {
    try {
      SS.clearError();
      ensurePrintsTable();
      ensureSpoolUsageCard();

      prints = await SS.api("/api/prints");
      if (!Array.isArray(prints)) prints = [];
      renderPrintsTable();
      await populateSpoolSelect();
    } catch (e) {
      SS.showError(e.message);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", load);
  } else {
    load();
  }
})();
