// Downloads a gcode file and turns it into toolpaths (js/gcode_parse.js) off the page's thread.
// in:  {url, token}   out: {type:"progress", loaded, total} ... then {type:"done", data} or {type:"error", message}
importScripts("/js/gcode_parse.js");

self.onmessage = async (event) => {
  const { url, token } = event.data || {};
  try {
    const headers = {};
    if (token) headers.Authorization = "Bearer " + token;
    const res = await fetch(url, { headers });
    if (!res.ok) {
      let detail = "";
      try { detail = (await res.json()).detail || ""; } catch (e) { /* not json */ }
      throw new Error(detail || "HTTP " + res.status);
    }
    // the server may gzip it; X-Gcode-Size is the real size either way
    const total = Number(res.headers.get("X-Gcode-Size") || res.headers.get("Content-Length") || 0);
    const parser = new self.GcodeParser();
    const reader = res.body.getReader();
    let last = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      parser.push(value);
      const now = Date.now();
      if (now - last > 150) {
        last = now;
        self.postMessage({ type: "progress", loaded: parser.bytes, total });
      }
    }
    const data = parser.finish();
    self.postMessage({ type: "done", data },
      [data.pos.buffer, data.attr.buffer, data.offs.buffer, data.layerStart.buffer, data.layerZ.buffer]);
  } catch (err) {
    self.postMessage({ type: "error", message: String((err && err.message) || err) });
  }
};
