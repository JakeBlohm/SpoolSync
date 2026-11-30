// G-code -> toolpaths for the 3D preview (preview.html). Plain script: loaded by js/gcode_worker.js with
// importScripts and by the tests with node's vm. Works on raw bytes (fed in chunks) so every segment keeps the
// byte offset of its line - the printer's virtual_sdcard.file_position then says how far the print is.
//
// Output (finish()): only extruding moves, as segments
//   pos      Float32Array, 6 per segment: x0 y0 z0 x1 y1 z1 (mm, Z up)
//   attr     Uint8Array, 4 per segment: tool (T0..), feature index (into features), part (index into objects,
//            0 = not in a labelled part), 0
//   objects  labelled parts (EXCLUDE_OBJECT_DEFINE/_START): [{name, center, polygon, min:[x,y,z], max:[x,y,z]}],
//            objects[0] = null
//   offs     Float64Array, byte offset of the line each segment came from
//   layerStart Uint32Array(layers + 1): first segment of each layer (+ total at the end), layerZ Float32Array
//   colours / types (per tool, from the file's ; filament_colour / ; filament_type), features (";TYPE:" names),
//   bounds {min:[x,y,z], max:[x,y,z]}, bed [x0,y0,x1,y1] or null, lineWidth, layerHeight, bytes, lines.
(function (root) {
  "use strict";

  const NL = 10, SEMI = 59, SPACE = 32, TAB = 9, CR = 13;

  function GcodeParser() {
    this.n = 0;
    this.cap = 1 << 16;
    this.pos = new Float32Array(this.cap * 6);
    this.attr = new Uint8Array(this.cap * 4);
    this.offs = new Float64Array(this.cap);
    this.layerStart = [];
    this.layerZ = [];
    this.layerPending = false;
    this.layerComments = false;
    this.x = 0; this.y = 0; this.z = 0; this.e = 0;
    this.absCoord = true; this.absExtrude = true;
    this.tool = 0;
    this.feature = 0;
    this.object = 0;
    this.objects = [null];
    this.objectIdx = {};
    this.features = ["Other"];
    this.featureIdx = { Other: 0 };
    this.colours = []; this.extruderColours = []; this.types = [];
    this.bed = null;
    this.lineWidth = 0; this.layerHeight = 0;
    this.min = [Infinity, Infinity, Infinity];
    this.max = [-Infinity, -Infinity, -Infinity];
    this.carry = null;      // bytes of an unfinished line from the previous chunk
    this.carryAt = 0;       // its byte offset
    this.bytes = 0;
    this.lines = 0;
    this.p = { X: NaN, Y: NaN, Z: NaN, E: NaN, I: NaN, J: NaN, R: NaN };
  }

  GcodeParser.prototype._grow = function () {
    this.cap *= 2;
    const pos = new Float32Array(this.cap * 6); pos.set(this.pos); this.pos = pos;
    const attr = new Uint8Array(this.cap * 4); attr.set(this.attr); this.attr = attr;
    const offs = new Float64Array(this.cap); offs.set(this.offs); this.offs = offs;
  };

  GcodeParser.prototype._seg = function (x0, y0, z0, x1, y1, z1, off) {
    if (this.layerPending || this.layerStart.length === 0 ||
        (!this.layerComments && this._zLayerChange(z0))) {
      this.layerStart.push(this.n);
      this.layerZ.push(Math.max(z0, z1));
      this.layerPending = false;
    }
    if (this.fixFirstZ) { this.layerZ[0] = Math.max(z0, z1); this.fixFirstZ = false; }
    if (this.n >= this.cap) this._grow();
    const i = this.n++;
    const p = this.pos, b = i * 6;
    p[b] = x0; p[b + 1] = y0; p[b + 2] = z0; p[b + 3] = x1; p[b + 4] = y1; p[b + 5] = z1;
    this.attr[i * 4] = this.tool > 255 ? 255 : this.tool;
    this.attr[i * 4 + 1] = this.feature;
    this.attr[i * 4 + 2] = this.object;
    if (this.object) {
      const o = this.objects[this.object];
      o.min[0] = Math.min(o.min[0], x0, x1); o.max[0] = Math.max(o.max[0], x0, x1);
      o.min[1] = Math.min(o.min[1], y0, y1); o.max[1] = Math.max(o.max[1], y0, y1);
      o.min[2] = Math.min(o.min[2], z0, z1); o.max[2] = Math.max(o.max[2], z0, z1);
    }
    this.offs[i] = off;
    const mn = this.min, mx = this.max;
    if (x0 < mn[0]) mn[0] = x0; if (x0 > mx[0]) mx[0] = x0;
    if (x1 < mn[0]) mn[0] = x1; if (x1 > mx[0]) mx[0] = x1;
    if (y0 < mn[1]) mn[1] = y0; if (y0 > mx[1]) mx[1] = y0;
    if (y1 < mn[1]) mn[1] = y1; if (y1 > mx[1]) mx[1] = y1;
    if (z0 < mn[2]) mn[2] = z0; if (z1 > mx[2]) mx[2] = z1;
  };

  // Files without layer comments: a new layer when the nozzle prints higher (or, sequential printing, much lower).
  GcodeParser.prototype._zLayerChange = function (z) {
    const cur = this.layerZ[this.layerZ.length - 1];
    return z > cur + 0.02 || z < cur - 0.5;
  };

  // ---- one line ------------------------------------------------------------------------------
  function isSpace(c) { return c === SPACE || c === TAB || c === CR; }

  GcodeParser.prototype._comment = function (buf, s, e) {
    // only short comments matter (config lines like flush matrices are long, thumbnails are base64)
    if (e - s > 4000) e = s + 4000;
    let str = "";
    for (let i = s; i < e; i++) str += String.fromCharCode(buf[i]);
    str = str.trim();
    if (str.startsWith(";TYPE:") || str.startsWith("; TYPE:") || str.startsWith(";FEATURE:")) {
      const name = str.slice(str.indexOf(":") + 1).trim() || "Other";
      let idx = this.featureIdx[name];
      if (idx === undefined) {
        idx = this.features.length < 255 ? this.features.length : 0;
        if (idx) { this.features.push(name); this.featureIdx[name] = idx; }
      }
      this.feature = idx;
      return;
    }
    if (str === ";LAYER_CHANGE" || str.startsWith(";LAYER:")) { // Orca/Prusa/Creality Print, Cura
      if (!this.layerComments && this.layerStart.length) {
        // moves before the first layer comment (a purge line) belong to the first layer
        this.layerStart.length = 1;
        this.layerZ.length = 1;
        this.layerComments = true;
        this.fixFirstZ = true;
        return;
      }
      this.layerComments = true;
      this.layerPending = true;
      return;
    }
    const m = /^;\s*([a-z_]+)\s*=\s*(.*)$/i.exec(str);
    if (!m) return;
    const key = m[1].toLowerCase(), val = m[2].trim();
    if (key === "filament_colour" || key === "filament_color") this.colours = val.split(/[;,]/).map((c) => c.trim().replace(/"/g, ""));
    else if (key === "extruder_colour" || key === "extruder_color") this.extruderColours = val.split(/[;,]/).map((c) => c.trim().replace(/"/g, ""));
    else if (key === "filament_type") this.types = val.split(";").map((t) => t.trim().replace(/"/g, ""));
    else if (key === "line_width" || (key === "outer_wall_line_width" && !this.lineWidth) || key === "extrusion_width") {
      const w = parseFloat(val);
      if (w > 0.05 && w < 3) this.lineWidth = w;
    } else if (key === "layer_height") {
      const h = parseFloat(val);
      if (h > 0.01 && h < 2) this.layerHeight = h;
    } else if (key === "printable_area" || key === "bed_shape") {
      const pts = val.split(",").map((pt) => pt.split("x").map(Number)).filter((pt) => pt.length === 2 && pt.every(isFinite));
      if (pts.length >= 3) {
        const xs = pts.map((pt) => pt[0]), ys = pts.map((pt) => pt[1]);
        this.bed = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
      }
    }
  };

  // Labelled parts: EXCLUDE_OBJECT_DEFINE NAME=.. CENTER=x,y POLYGON=[[x,y],..], _START NAME=.., _END.
  GcodeParser.prototype._excludeObject = function (buf, s, e) {
    if (e - s > 20000) return;
    let str = "";
    for (let i = s; i < e; i++) str += String.fromCharCode(buf[i]);
    const m = /^EXCLUDE_OBJECT_(DEFINE|START|END)\b(.*)$/i.exec(str.split(";")[0].trim());
    if (!m) return;
    const kind = m[1].toUpperCase(), rest = m[2];
    if (kind === "END") { this.object = 0; return; }
    const nm = /\bNAME=("[^"]*"|\S+)/i.exec(rest);
    if (!nm) return;
    const name = nm[1].replace(/"/g, "");
    const idx = this._objectIndex(name);
    if (kind === "START") { this.object = idx; return; }
    if (!idx) return;
    const o = this.objects[idx];
    const cm = /\bCENTER=(-?[\d.]+),(-?[\d.]+)/i.exec(rest);
    if (cm) o.center = [parseFloat(cm[1]), parseFloat(cm[2])];
    const pm = /\bPOLYGON=(\[\[.*\]\])/i.exec(rest);
    if (pm) { try { o.polygon = JSON.parse(pm[1]); } catch (err) { /* ignore a bad polygon */ } }
  };

  GcodeParser.prototype._objectIndex = function (name) {
    const key = name.toUpperCase();
    let idx = this.objectIdx[key];
    if (idx === undefined) {
      if (this.objects.length > 255) return 0;
      idx = this.objects.length;
      this.objects.push({ name, center: null, polygon: null, min: [Infinity, Infinity, Infinity], max: [-Infinity, -Infinity, -Infinity] });
      this.objectIdx[key] = idx;
    }
    return idx;
  };

  // Number at buf[i..]: returns the value (NaN if none) and leaves the next index in numEnd.
  let numEnd = 0;
  function readNumber(buf, i, e) {
    let neg = false, v = 0, any = false;
    if (buf[i] === 45) { neg = true; i++; } else if (buf[i] === 43) i++;
    while (i < e && buf[i] >= 48 && buf[i] <= 57) { v = v * 10 + (buf[i] - 48); i++; any = true; }
    if (i < e && buf[i] === 46) {
      i++;
      let scale = 0.1;
      while (i < e && buf[i] >= 48 && buf[i] <= 57) { v += (buf[i] - 48) * scale; scale *= 0.1; i++; any = true; }
    }
    if (any && i < e && (buf[i] === 101 || buf[i] === 69) && (buf[i + 1] === 45 || buf[i + 1] === 43 || (buf[i + 1] >= 48 && buf[i + 1] <= 57))) {
      i++;
      let eneg = false, ex = 0;
      if (buf[i] === 45) { eneg = true; i++; } else if (buf[i] === 43) i++;
      while (i < e && buf[i] >= 48 && buf[i] <= 57) { ex = ex * 10 + (buf[i] - 48); i++; }
      v *= Math.pow(10, eneg ? -ex : ex);
    }
    numEnd = i;
    return any ? (neg ? -v : v) : NaN;
  }

  GcodeParser.prototype._line = function (buf, s, e, off) {
    this.lines++;
    while (s < e && isSpace(buf[s])) s++;
    if (s >= e) return;
    let c = buf[s];
    if (c === SEMI) return this._comment(buf, s, e);
    if (c === 78 /* N line number */) {
      s++;
      while (s < e && !isSpace(buf[s])) s++;
      while (s < e && isSpace(buf[s])) s++;
      if (s >= e) return;
      c = buf[s];
    }
    if (c >= 97) c -= 32;
    if (c === 69) return this._excludeObject(buf, s, e); // EXCLUDE_OBJECT_*
    if (c !== 71 && c !== 77 && c !== 84) return; // G, M, T
    const code = readNumber(buf, s + 1, e);
    let i = numEnd;
    if (c === 84) {
      if (code >= 0 && code === Math.floor(code)) this.tool = code;
      return;
    }
    if (c === 77) {
      if (code === 82) this.absExtrude = true;
      else if (code === 83) this.absExtrude = false;
      return;
    }
    // G
    if (code === 90) { this.absCoord = true; return; }
    if (code === 91) { this.absCoord = false; return; }
    const move = code === 0 || code === 1, arc = code === 2 || code === 3;
    if (!move && !arc && code !== 92 && code !== 28) return;
    const p = this.p;
    p.X = p.Y = p.Z = p.E = p.I = p.J = p.R = NaN;
    let any28 = false;
    while (i < e) {
      let k = buf[i];
      if (k === SEMI) break;
      if (k >= 97) k -= 32;
      if (k >= 65 && k <= 90) {
        const v = readNumber(buf, i + 1, e);
        i = numEnd;
        switch (k) {
          case 88: p.X = v; any28 = true; break;
          case 89: p.Y = v; any28 = true; break;
          case 90: p.Z = v; any28 = true; break;
          case 69: p.E = v; break;
          case 73: p.I = v; break;
          case 74: p.J = v; break;
          case 82: p.R = v; break;
        }
      } else i++;
    }
    if (code === 92) {
      if (!isNaN(p.X)) this.x = p.X;
      if (!isNaN(p.Y)) this.y = p.Y;
      if (!isNaN(p.Z)) this.z = p.Z;
      if (!isNaN(p.E)) this.e = p.E;
      return;
    }
    if (code === 28) {
      if (!any28) { this.x = 0; this.y = 0; this.z = 0; }
      else {
        if (!isNaN(p.X)) this.x = 0;
        if (!isNaN(p.Y)) this.y = 0;
        if (!isNaN(p.Z)) this.z = 0;
      }
      return;
    }
    const rel = !this.absCoord;
    const x0 = this.x, y0 = this.y, z0 = this.z;
    const x1 = isNaN(p.X) ? x0 : rel ? x0 + p.X : p.X;
    const y1 = isNaN(p.Y) ? y0 : rel ? y0 + p.Y : p.Y;
    const z1 = isNaN(p.Z) ? z0 : rel ? z0 + p.Z : p.Z;
    let de = 0;
    if (!isNaN(p.E)) {
      if (this.absCoord && this.absExtrude) { de = p.E - this.e; this.e = p.E; }
      else { de = p.E; this.e += p.E; }
    }
    this.x = x1; this.y = y1; this.z = z1;
    if (de <= 0) return; // travel or retract/prime
    if (move) {
      if (x1 !== x0 || y1 !== y0 || z1 !== z0) this._seg(x0, y0, z0, x1, y1, z1, off);
      return;
    }
    this._arc(code === 2, x0, y0, z0, x1, y1, z1, p, off);
  };

  GcodeParser.prototype._arc = function (cw, x0, y0, z0, x1, y1, z1, p, off) {
    let cx, cy;
    if (!isNaN(p.I) || !isNaN(p.J)) {
      cx = x0 + (isNaN(p.I) ? 0 : p.I);
      cy = y0 + (isNaN(p.J) ? 0 : p.J);
    } else if (!isNaN(p.R)) {
      const dx = x1 - x0, dy = y1 - y0, d = Math.hypot(dx, dy);
      const r = Math.abs(p.R);
      if (d === 0 || d > 2 * r) { this._seg(x0, y0, z0, x1, y1, z1, off); return; }
      const h = Math.sqrt(r * r - (d / 2) * (d / 2));
      // centre on the side that gives the short arc for R>0 (long arc for R<0)
      const side = (cw ? 1 : -1) * (p.R < 0 ? -1 : 1);
      cx = (x0 + x1) / 2 - side * h * dy / d;
      cy = (y0 + y1) / 2 + side * h * dx / d;
    } else { this._seg(x0, y0, z0, x1, y1, z1, off); return; }
    const r = Math.hypot(x0 - cx, y0 - cy);
    let a0 = Math.atan2(y0 - cy, x0 - cx), a1 = Math.atan2(y1 - cy, x1 - cx);
    let sweep = a1 - a0;
    if (cw) { if (sweep >= -1e-9) sweep -= 2 * Math.PI; }
    else if (sweep <= 1e-9) sweep += 2 * Math.PI;
    const len = Math.abs(sweep) * r;
    const steps = Math.max(1, Math.min(720, Math.ceil(len / 0.8), Math.ceil(Math.abs(sweep) / (Math.PI / 24))));
    let px = x0, py = y0, pz = z0;
    for (let s = 1; s <= steps; s++) {
      const t = s / steps;
      const a = a0 + sweep * t;
      const nx = s === steps ? x1 : cx + r * Math.cos(a);
      const ny = s === steps ? y1 : cy + r * Math.sin(a);
      const nz = z0 + (z1 - z0) * t;
      this._seg(px, py, pz, nx, ny, nz, off);
      px = nx; py = ny; pz = nz;
    }
  };

  // Feed the next chunk of the file (Uint8Array).
  GcodeParser.prototype.push = function (chunk) {
    let buf = chunk, base = this.bytes;
    if (this.carry) {
      buf = new Uint8Array(this.carry.length + chunk.length);
      buf.set(this.carry); buf.set(chunk, this.carry.length);
      base = this.carryAt;
      this.carry = null;
    }
    this.bytes += chunk.length;
    let s = 0;
    const len = buf.length;
    for (let i = 0; i < len; i++) {
      if (buf[i] === NL) {
        this._line(buf, s, i, base + s);
        s = i + 1;
      }
    }
    if (s < len) { this.carry = buf.slice(s); this.carryAt = base + s; }
  };

  GcodeParser.prototype.finish = function () {
    if (this.carry) { this._line(this.carry, 0, this.carry.length, this.carryAt); this.carry = null; }
    const n = this.n;
    const layerStart = new Uint32Array(this.layerStart.length + 1);
    layerStart.set(this.layerStart); layerStart[this.layerStart.length] = n;
    let colours = this.colours.length ? this.colours : this.extruderColours;
    colours = colours.map((c) => (/^#?[0-9a-f]{6}([0-9a-f]{2})?$/i.test(c) ? "#" + c.replace("#", "").slice(0, 6).toUpperCase() : ""));
    return {
      n,
      pos: this.pos.slice(0, n * 6),
      attr: this.attr.slice(0, n * 4),
      objects: this.objects,
      offs: this.offs.slice(0, n),
      layerStart,
      layerZ: Float32Array.from(this.layerZ),
      colours,
      types: this.types,
      features: this.features,
      bounds: n ? { min: this.min.slice(), max: this.max.slice() } : null,
      bed: this.bed,
      lineWidth: this.lineWidth || 0.42,
      layerHeight: this.layerHeight || 0.2,
      bytes: this.bytes,
      lines: this.lines,
    };
  };

  // Convenience for tests: parse a whole string / byte array at once.
  GcodeParser.parse = function (input, chunkSize) {
    const bytes = typeof input === "string" ? new TextEncoder().encode(input) : input;
    const parser = new GcodeParser();
    const size = chunkSize || bytes.length || 1;
    for (let i = 0; i < bytes.length; i += size) parser.push(bytes.subarray(i, i + size));
    return parser.finish();
  };

  // Last segment printed by the time the printer has read `offset` bytes (-1 = none yet).
  GcodeParser.segmentAt = function (offs, n, offset) {
    let lo = 0, hi = n - 1, best = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (offs[mid] < offset) { best = mid; lo = mid + 1; } else hi = mid - 1;
    }
    return best;
  };

  // Layer index holding segment `seg`.
  GcodeParser.layerOf = function (layerStart, seg) {
    let lo = 0, hi = layerStart.length - 2, best = 0;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (layerStart[mid] <= seg) { best = mid; lo = mid + 1; } else hi = mid - 1;
    }
    return best;
  };

  root.GcodeParser = GcodeParser;
})(typeof self !== "undefined" ? self : globalThis);
