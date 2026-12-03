(function () {
  "use strict";

  if (!window.SS) return;

  const SVG_NS = "http://www.w3.org/2000/svg";
  let prints = [];
  let currency = "£";

  function money(v) {
    const n = Number(v);
    if (v === null || v === undefined || !Number.isFinite(n)) return "";
    return currency + n.toFixed(2);
  }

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
        SS.el("th", {}, "Cost"),
        SS.el("th", {}, "Notes")
      )
    );
    table.appendChild(thead);

    const tbody = document.createElement("tbody");

    if (!prints.length) {
      tbody.appendChild(SS.el("tr", {}, SS.el("td", { colspan: "6" }, "No prints yet")));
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
            SS.el("span", { title: item.cost != null ? money(item.cost) : "No price for this spool" },
              `${item.label || "Spool"}: ${formatUsageGrams(item.grams)}`)
          );
        });
      }

      const costCell = SS.el("td", { class: "num" });
      if (print.cost != null) {
        costCell.append(money(print.cost));
        if (!print.cost_complete) {
          costCell.append(" ", SS.el("span", { class: "meta", title: "Some spools have no price: set Cost per kg on the preset or colour, or a default in Settings" }, "+ ?"));
        }
      } else if (usageItems.length) {
        costCell.append(SS.el("span", { class: "meta", title: "Set Cost per kg on the preset or colour, or a default in Settings" }, "no price"));
      } else {
        costCell.textContent = "—";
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
          costCell,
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

  function monthName(m) {
    const [y, mo] = String(m).split("-").map(Number);
    if (!y || !mo) return String(m);
    return new Date(Date.UTC(y, mo - 1, 1)).toLocaleDateString(undefined, { month: "short", year: "numeric", timeZone: "UTC" });
  }

  function renderSpending(data) {
    const card = $("spend-card");
    if (!card) return;
    const months = data && Array.isArray(data.months) ? data.months : [];
    const body = $("spend-body");
    clearNode(body);
    if (!months.length) {
      body.append(SS.el("p", { class: "meta" }, "Nothing charged yet."));
      return;
    }
    const now = months[0];
    const total = months.reduce((a, m) => a + (Number(m.cost) || 0), 0);
    const unpriced = months.reduce((a, m) => a + (Number(m.unpriced_g) || 0), 0);
    body.append(SS.el("div", { class: "spend-stats" },
      SS.el("div", {}, SS.el("div", { class: "meta" }, monthName(now.month)), SS.el("strong", {}, money(now.cost)),
        SS.el("div", { class: "meta" }, SS.kg(now.grams) + " · " + now.prints + " print" + (now.prints === 1 ? "" : "s"))),
      SS.el("div", {}, SS.el("div", { class: "meta" }, "Last " + months.length + " month" + (months.length === 1 ? "" : "s")),
        SS.el("strong", {}, money(total)),
        SS.el("div", { class: "meta" }, SS.kg(months.reduce((a, m) => a + (Number(m.grams) || 0), 0))))));
    const max = Math.max(...months.map((m) => Number(m.cost) || 0)) || 1;
    const list = SS.el("div", { class: "spend-bars" });
    months.forEach((m) => {
      const pct = Math.round(100 * (Number(m.cost) || 0) / max);
      const bar = SS.el("div", { class: "spend-bar" });
      bar.style.width = pct + "%";
      list.append(SS.el("div", { class: "spend-row" },
        SS.el("span", { class: "spend-month" }, monthName(m.month)),
        SS.el("div", { class: "spend-track" }, bar),
        SS.el("span", { class: "spend-val" }, money(m.cost)),
        SS.el("span", { class: "meta spend-g" }, SS.kg(m.grams))));
    });
    body.append(list);
    if (unpriced > 0) {
      body.append(SS.el("p", { class: "meta" }, SS.kg(unpriced) + " used from spools with no price is left out. " +
        "Set Cost per kg on the preset (Presets > Orca settings) or a default in Settings."));
    }
  }

  async function load() {
    try {
      SS.clearError();
      ensurePrintsTable();
      ensureSpoolUsageCard();

      let spend = null;
      try {
        spend = await SS.api("/api/costs/monthly");
        if (spend && spend.currency) currency = spend.currency;
      } catch (e) { /* older server: no costs */ }
      prints = await SS.api("/api/prints");
      renderSpending(spend);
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
