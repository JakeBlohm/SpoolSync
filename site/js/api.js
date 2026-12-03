// Shared helpers for every page. Exposes window.SS.
window.SS = {
  // the /ws hello carries the server's build: a page left open across an update reloads itself
  // so its JS matches the server (else e.g. a new toolhead state showed as "undefined")
  noteServerBuild(data) {
    let msg = null;
    try { msg = typeof data === "string" ? JSON.parse(data) : data; } catch (e) { return false; }
    if (!msg || msg.type !== "hello" || !msg.build) return false;
    if (window.__ssBuild && window.__ssBuild !== msg.build) {
      location.reload();
    }
    window.__ssBuild = msg.build;
    return true;
  },

  async api(path, options = {}) {
    const headers = { "Content-Type": "application/json" };
    const token = localStorage.getItem("spoolsync_token");
    if (token) headers["Authorization"] = "Bearer " + token;
    const opts = { method: options.method || "GET", headers };
    if (options.body !== undefined) opts.body = JSON.stringify(options.body);
    const res = await fetch(path, opts);
    const data = res.status === 204 ? null : await res.json();
    if (!res.ok) throw new Error((data && data.detail) || ("HTTP " + res.status));
    return data;
  },
  el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") node.className = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    }
    for (const c of children) node.append(c instanceof Node ? c : document.createTextNode(String(c)));
    return node;
  },
  grams(g) { return g === null || g === undefined ? "?" : Math.round(g) + " g"; },
  date(iso) { return iso ? iso.replace("T", " ").slice(0, 16) : ""; },
  moistureBadge(spool) {
    const status =
      spool && spool.moisture_status === "dry"
        ? "dry"
        : spool && spool.moisture_status === "needs drying"
          ? "needs drying"
          : "ok";
    const cls =
      status === "dry"
        ? "badge badge-dry"
        : status === "needs drying"
          ? "badge badge-needs-drying"
          : "badge badge-ok";
    return SS.el("span", { class: cls, title: "Estimate" }, status);
  },
  // ---- shared look -----------------------------------------------------------------------
  // Nearest everyday colour name for a hex colour (used when a spool has no colour name).
  colourName(hex) {
    const m = /^#?([0-9a-f]{6})$/i.exec(hex || "");
    if (!m) return "";
    const n = parseInt(m[1], 16);
    const r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    let best = "", bestD = Infinity;
    for (const [name, h] of SS._COLOURS) {
      const c = parseInt(h, 16);
      const dr = r - ((c >> 16) & 255), dg = g - ((c >> 8) & 255), db = b - (c & 255);
      const d = 2 * dr * dr + 4 * dg * dg + 3 * db * db;
      if (d < bestD) { bestD = d; best = name; }
    }
    return best;
  },
  _COLOURS: [
    ["Black", "000000"], ["Charcoal", "36454f"], ["Dark grey", "555555"], ["Grey", "8c8c8c"],
    ["Light grey", "c8c8c8"], ["White", "ffffff"], ["Ivory", "f4efe1"], ["Beige", "d8c3a5"],
    ["Brown", "6b4226"], ["Tan", "c19a6b"], ["Red", "d32f2f"], ["Dark red", "8b0000"],
    ["Pink", "f48fb1"], ["Hot pink", "ff1493"], ["Magenta", "c2185b"], ["Orange", "f57c00"],
    ["Peach", "ffb38a"], ["Yellow", "fdd835"], ["Gold", "c9a227"], ["Olive", "808000"],
    ["Lime", "9ccc65"], ["Green", "2e7d32"], ["Dark green", "1b4d2e"], ["Mint", "98e2c6"],
    ["Teal", "00897b"], ["Cyan", "00bcd4"], ["Sky blue", "81d4fa"], ["Blue", "1e63d6"],
    ["Navy", "1a237e"], ["Purple", "7b1fa2"], ["Lavender", "b39ddb"], ["Silver", "b0b4b8"],
    ["Bronze", "8c6a3f"], ["Copper", "b87333"],
  ],
  FINISHES: ["", "matte", "silk", "transparent", "glow", "marble", "sparkle", "metallic", "wood", "carbon"],
  // multi-colour styles (separate from the finish): value -> label
  COLOUR_STYLES: [["", "Solid"], ["dual", "Two-tone"], ["gradient", "Gradient"], ["multi", "Multi / rainbow"]],
  styleLabel(style) { return (SS.COLOUR_STYLES.find(([v]) => v === style) || ["", ""])[1]; },
  // CSS background for a multi-colour chip (null = solid)
  colourBackground(style, hexes) {
    const list = (hexes || []).filter((h) => /^#[0-9a-f]{6}$/i.test(h));
    if (style === "multi") {
      const cols = list.length >= 2 ? list : ["#ff3b30", "#ffcc00", "#34c759", "#0a84ff", "#bf5af2"];
      return "conic-gradient(from 200deg, " + [...cols, cols[0]].join(", ") + ")";
    }
    if (list.length < 2) return null;
    if (style === "gradient") return "linear-gradient(135deg, " + list.join(", ") + ")";
    // two-tone: hard split, one band per colour
    const step = 100 / list.length;
    return "linear-gradient(135deg, " + list.map((h, i) => h + " " + (i * step) + "% " + ((i + 1) * step) + "%").join(", ") + ")";
  },
  // mirror of inventory.guess_finish (server decides; this is only for labels)
  guessFinish(name) {
    const t = String(name || "").toLowerCase();
    const words = [["silk", "silk"], ["matte", "matte"], ["matt", "matte"], ["transparent", "transparent"],
      ["translucent", "transparent"], ["clear", "transparent"], ["glow", "glow"], ["marble", "marble"],
      ["sparkle", "sparkle"], ["glitter", "sparkle"], ["galaxy", "sparkle"], ["metal", "metallic"],
      ["wood", "wood"], ["-cf", "carbon"], [" cf", "carbon"], ["carbon", "carbon"]];
    const hit = words.find(([w]) => t.includes(w));
    return hit ? hit[1] : "";
  },
  cap(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : ""; },
  // "Cherry Red PLA Matte · Sunlu": colour, material, finish, then the brand (as the server's label)
  spoolName(spool) {
    if (!spool) return "";
    const colour = SS.spoolColourName(spool);
    const finish = spool.finish && !colour.toLowerCase().includes(String(spool.finish).toLowerCase()) ? SS.cap(spool.finish) : "";
    const name = [colour, spool.material, finish].filter(Boolean).join(" ");
    if (name) return spool.brand ? name + " · " + spool.brand : name;
    return spool.label || spool.brand || "Spool " + spool.id;
  },
  spoolColourName(spool) {
    return (spool && spool.colour_name) || SS.colourName(spool && spool.colour_hex) || "";
  },
  moistureText(spool) {
    const st = spool && spool.moisture_status;
    return st === "dry" ? "Dry" : st === "needs drying" ? "Needs drying" : "OK";
  },
  // Rounded colour chip with the finish drawn over it and a moisture dot in the corner.
  swatch(spool, size) {
    const s = spool || {};
    const hex = /^#[0-9a-f]{6}$/i.test(s.colour_hex || "") ? s.colour_hex : "#888888";
    const finish = s.finish || "";
    const moist = s.moisture_status === "dry" ? "dry" : s.moisture_status === "needs drying" ? "wet" : s.moisture_status ? "ok" : "";
    const el = SS.el("span", { class: "chip" + (size ? " chip-" + size : "") + (finish ? " finish-" + finish : "") });
    el.style.setProperty("--c", hex);
    const style = s.colour_style || "";
    const bg = SS.colourBackground(style, s.colours || s.hexes);
    if (bg) el.style.background = bg;
    const tip = [SS.spoolColourName(s), style ? SS.styleLabel(style) : "", finish ? SS.cap(finish) : "", s.moisture_status ? SS.moistureText(s) : ""]
      .filter(Boolean).join(" · ");
    el.title = tip;
    if (moist) el.append(SS.el("span", { class: "moist moist-" + moist }));
    return el;
  },
  duration(sec) {
    if (sec === null || sec === undefined || !Number.isFinite(Number(sec))) return "–";
    const m = Math.round(Number(sec) / 60);
    if (m < 60) return m + "m";
    return Math.floor(m / 60) + "h " + String(m % 60).padStart(2, "0") + "m";
  },
  bytes(n) {
    n = Number(n) || 0;
    if (n < 1024) return n + " B";
    if (n < 1048576) return (n / 1024).toFixed(0) + " KB";
    return (n / 1048576).toFixed(1) + " MB";
  },
  kg(g) {
    g = Number(g) || 0;
    return g >= 1000 ? (g / 1000).toFixed(g >= 10000 ? 0 : 1) + " kg" : Math.round(g) + " g";
  },
  showError(msg) { const b = document.getElementById("error"); b.classList.remove("info"); b.textContent = msg; },
  showInfo(msg) { const b = document.getElementById("error"); b.classList.add("info"); b.textContent = msg; },
  clearError() { const b = document.getElementById("error"); b.classList.remove("info"); b.textContent = ""; },
};

// Inside the SpoolSync phone app (Android WebView) the page can use the phone's NFC through
// window.SpoolSyncApp. SS.app is null in a normal browser.
SS.app = (function () {
  const n = window.SpoolSyncApp;
  if (!n) return null;
  let nfc = false;
  try { nfc = !!n.hasNfc(); } catch (e) { nfc = false; }
  return {
    nfc,
    writeTag(id) { n.writeTag(Number(id)); },
    scanTag() { n.scanTag(); },
    settings() { n.openSettings(); },
  };
})();

(function () {
  if (!SS.app) return;
  function addAppNav() {
    document.body.classList.add("in-app");
    const nav = document.querySelector(".nav");
    if (!nav || nav.querySelector(".nav-app")) return;
    if (SS.app.nfc) {
      nav.append(SS.el("a", { href: "#", class: "nav-app", title: "Read an NFC tag",
        onclick: (e) => { e.preventDefault(); SS.app.scanTag(); } }, "Scan tag"));
    }
    nav.append(SS.el("a", { href: "#", class: "nav-app", title: "Phone app: server address and token",
      onclick: (e) => { e.preventDefault(); SS.app.settings(); } }, "App"));
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", addAppNav);
  else addAppNav();
})();

// Small dot on the Settings tab when an update is waiting (from the server's last check).
(function () {
  function mark() {
    SS.api("/api/system/version").then((v) => {
      const n = v && v.enabled && v.last_check && v.last_check.available;
      const link = document.querySelector('.nav a[data-nav="settings"]');
      if (!n || !link || link.querySelector(".update-dot")) return;
      const dot = document.createElement("span");
      dot.className = "update-dot";
      dot.title = n + " update(s) available";
      link.append(dot);
    }).catch(() => {});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mark);
  else mark();
})();

if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(e => console.warn('sw', e));
