// Shared helpers for every page. Exposes window.SS.
window.SS = {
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
  showError(msg) { const b = document.getElementById("error"); b.textContent = msg; },
  clearError() { document.getElementById("error").textContent = ""; },
};

if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(e => console.warn('sw', e));
