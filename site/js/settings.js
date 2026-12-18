(function () {
  "use strict";

  if (!window.SS) return;

  function $(id) {
    return document.getElementById(id);
  }

  function toNumber(value, fallback) {
    const n = Number(value);
    return Number.isFinite(n) ? n : fallback;
  }

  function ensureStatusCard() {
    let card = $("status-card");
    if (card) return card;

    const app = $("app");
    if (!app) return null;

    card = SS.el("section", { class: "card", id: "status-card" });
    card.appendChild(SS.el("h2", {}, "Status"));
    app.appendChild(card);
    return card;
  }

  function statusList(items) {
    const list = SS.el("ul", { class: "status-list" });
    for (const [label, value] of items) {
      list.appendChild(
        SS.el(
          "li",
          {},
          SS.el("span", { class: "status-label" }, label),
          ": ",
          String(value)
        )
      );
    }
    return list;
  }

  function maskQrText(text) {
    if (typeof text !== "string") return "";
    const match = text.match(/token=([^&]*)/);
    if (match && match[1]) {
      return text.replace(/token=[^&]*/, "token=****");
    }
    return text;
  }

  let qrTimer = null;

  async function drawQr() {
    const input = $("app-url");
    const svg = $("qr");
    const textEl = $("qr-text");
    if (!input || !svg) return;

    const value = input.value.trim();
    try {
      SS.clearError();
      const data = await SS.api("/api/qr?url=" + encodeURIComponent(value));
      const matrix = data && Array.isArray(data.matrix) ? data.matrix : [];
      const n = matrix.length;

      while (svg.firstChild) {
        svg.removeChild(svg.firstChild);
      }

      if (n > 0) {
        svg.setAttribute("viewBox", "0 0 " + n + " " + n);
        const ns = "http://www.w3.org/2000/svg";

        const background = document.createElementNS(ns, "rect");
        background.setAttribute("x", "0");
        background.setAttribute("y", "0");
        background.setAttribute("width", String(n));
        background.setAttribute("height", String(n));
        background.setAttribute("fill", "white");
        svg.appendChild(background);

        for (let y = 0; y < n; y += 1) {
          const row = matrix[y] || [];
          for (let x = 0; x < row.length; x += 1) {
            if (row[x] === 1) {
              const cell = document.createElementNS(ns, "rect");
              cell.setAttribute("x", String(x));
              cell.setAttribute("y", String(y));
              cell.setAttribute("width", "1");
              cell.setAttribute("height", "1");
              cell.setAttribute("fill", "black");
              cell.setAttribute("shape-rendering", "crispEdges");
              svg.appendChild(cell);
            }
          }
        }
      }

      if (textEl) {
        textEl.textContent = maskQrText(data && data.text ? data.text : "");
      }
    } catch (e) {
      SS.showError(e.message);
    }
  }

  function scheduleQr() {
    clearTimeout(qrTimer);
    qrTimer = setTimeout(drawQr, 300);
  }

  async function loadSettings() {
    const data = await SS.api("/api/settings");
    const cfg = data && typeof data === "object" ? data : {};

    const printer = cfg.printer && typeof cfg.printer === "object" ? cfg.printer : {};
    const camera = cfg.camera && typeof cfg.camera === "object" ? cfg.camera : {};
    const spools = cfg.spools && typeof cfg.spools === "object" ? cfg.spools : {};
    const api = cfg.api && typeof cfg.api === "object" ? cfg.api : {};

    const adapter = cfg.adapter !== undefined ? cfg.adapter : printer.adapter;
    const host = cfg.host !== undefined ? cfg.host : printer.host;
    const port = cfg.port !== undefined ? cfg.port : printer.port;
    const pollSeconds = cfg.poll_seconds !== undefined ? cfg.poll_seconds : printer.poll_seconds;
    const cameraUrl = cfg.camera_url !== undefined ? cfg.camera_url : camera.go2rtc_url;
    const threshold =
      cfg.default_low_threshold !== undefined ? cfg.default_low_threshold : spools.low_threshold_g;
    const token = cfg.token !== undefined ? cfg.token : api.token;

    const adapterSelect = $("adapter-select");
    if (adapterSelect) {
      const existing = new Set(Array.from(adapterSelect.options).map((o) => o.value));
      ["fake", "moonraker", "creality_ws"].forEach((value) => {
        if (!existing.has(value)) {
          adapterSelect.appendChild(SS.el("option", { value }, value));
        }
      });

      const desired = String(adapter || "fake");
      adapterSelect.value = desired;
      if (adapterSelect.value !== desired) {
        adapterSelect.value = "fake";
      }
    }

    const hostInput = $("host-input");
    if (hostInput) hostInput.value = String(host || "");

    const portInput = $("port-input");
    if (portInput) portInput.value = String(toNumber(port, 0));

    const pollInput = $("poll-input");
    if (pollInput) pollInput.value = String(toNumber(pollSeconds, 5));

    const cameraInput = $("camera-input");
    if (cameraInput) cameraInput.value = String(cameraUrl || "");

    const thresholdInput = $("threshold-input");
    if (thresholdInput) thresholdInput.value = String(toNumber(threshold, 100));

    const tokenInput = $("token-input");
    if (tokenInput) tokenInput.value = String(token || "");

    const currencyInput = $("currency-input");
    if (currencyInput) currencyInput.value = String(spools.currency || "£");
    const costInput = $("default-cost-input");
    if (costInput) costInput.value = Number(spools.default_cost_per_kg) > 0 ? String(spools.default_cost_per_kg) : "";

    localStorage.setItem("spoolsync_token", String(token || ""));
  }

  function collectForm() {
    const adapterSelect = $("adapter-select");
    const hostInput = $("host-input");
    const portInput = $("port-input");
    const pollInput = $("poll-input");
    const cameraInput = $("camera-input");
    const thresholdInput = $("threshold-input");
    const tokenInput = $("token-input");
    const currencyInput = $("currency-input");
    const costInput = $("default-cost-input");

    return {
      currency: (currencyInput ? currencyInput.value.trim() : "") || "£",
      default_cost_per_kg: Math.max(0, toNumber(costInput ? costInput.value : 0, 0)),
      adapter: adapterSelect ? adapterSelect.value : "fake",
      host: hostInput ? hostInput.value.trim() : "",
      port: toNumber(portInput ? portInput.value : 0, 0),
      poll_seconds: toNumber(pollInput ? pollInput.value : 5, 5),
      camera_url: cameraInput ? cameraInput.value.trim() : "",
      default_low_threshold: toNumber(thresholdInput ? thresholdInput.value : 100, 100),
      token: tokenInput ? tokenInput.value : localStorage.getItem("spoolsync_token") || "",
    };
  }

  async function saveSettings(event) {
    if (event) event.preventDefault();

    const values = collectForm();
    const body = {
      adapter: values.adapter,
      host: values.host,
      port: values.port,
      poll_seconds: values.poll_seconds,
      camera_url: values.camera_url,
      default_low_threshold: values.default_low_threshold,
      token: values.token,
      printer: {
        adapter: values.adapter,
        host: values.host,
        port: values.port,
        poll_seconds: values.poll_seconds,
      },
      camera: {
        go2rtc_url: values.camera_url,
      },
      spools: {
        low_threshold_g: values.default_low_threshold,
        currency: values.currency,
        default_cost_per_kg: values.default_cost_per_kg,
      },
      api: {
        token: values.token,
      },
    };

    try {
      await SS.api("/api/settings", { method: "PUT", body });
      localStorage.setItem("spoolsync_token", values.token);

      const message = $("save-message");
      if (message) {
        message.textContent = "Saved. Restart SpoolSync to apply printer changes.";
      }
    } catch (e) {
      SS.showError(e.message);
    }
  }

  async function loadStatus() {
    const card = ensureStatusCard();
    if (!card) return;

    const data = await SS.api("/api/printer");
    const printer = data && typeof data === "object" ? data : {};

    const existing = card.querySelector("ul.status-list");
    if (existing) existing.remove();

    const host = printer.host || "";
    const port = toNumber(printer.port, 0);
    const hostPort = host ? host + ":" + port : "not set";

    card.appendChild(
      statusList([
        ["Adapter", printer.adapter || ""],
        ["Host", hostPort],
        ["Connected", printer.connected ? "yes" : "no"],
        ["State", printer.state || ""],
      ])
    );
  }

  async function load() {
    try {
      SS.clearError();

      const form = $("settings-form");
      if (form) {
        form.addEventListener("submit", saveSettings);
      }

      const appUrl = $("app-url");
      if (appUrl) {
        // The phone app can't get through the Google sign-in, so use the LAN address even when
        // this page was opened through it (a gated URL in the QR code = HTTP 401 in the app).
        appUrl.value = location.origin;
        try {
          const setup = await SS.api("/api/orca/setup");
          if (setup && setup.lan_url) appUrl.value = setup.lan_url;
        } catch (e) { /* keep the page's own address */ }
        appUrl.addEventListener("input", scheduleQr);
      }

      await loadSettings();
      drawQr();
      loadAppVersion();
      await loadStatus();
    } catch (e) {
      SS.showError(e.message);
    }
  }

  // the phone app build that /app/SpoolSync.apk serves (outside /api: no token needed)
  async function loadAppVersion() {
    const label = $("app-version");
    const link = $("app-download");
    if (!label) return;
    try {
      const res = await fetch("/app/version", { cache: "no-store" });
      const info = await res.json();
      if (info.available) {
        const mb = (info.size / 1048576).toFixed(1);
        label.textContent = `Latest build: ${info.version || "unknown version"} (${mb} MB)`;
      } else {
        label.textContent = `Not available yet: ${info.error || "no app build yet"}`;
        if (link) link.classList.add("disabled");
      }
    } catch (e) {
      label.textContent = "Couldn't check the app build";
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", load);
  } else {
    load();
  }
})();
