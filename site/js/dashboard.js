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
  } = DH;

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
      info.append(SS.el("span", {}, spoolText(slot) || ""));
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
              await SS.api(`/api/spools/${id}/load`, { method: "POST" });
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

  function renderCamera(printer) {
    const card = document.getElementById("camera");
    if (!card) return;
    card.textContent = "";
    card.append(SS.el("h2", {}, "Camera"));

    const url = printer && printer.camera_url;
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

  async function load() {
    try {
      SS.clearError();
      const [slots, printer] = await Promise.all([
        SS.api("/api/slots"),
        SS.api("/api/printer"),
      ]);
      await renderSlots(slots);
      renderPrinter(printer);
      renderCamera(printer);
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
