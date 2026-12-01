// WebGL2 toolpath renderer for preview.html. Each extrusion segment is drawn as an instanced quad that
// faces the camera and is shaded like a round bead, so a few million segments stay smooth on a phone.
// No libraries. window.GcodeView(canvas) -> { setData, setRange, setMode, setMarker, view, redraw, destroy }.
(function () {
  "use strict";

  const VS = `#version 300 es
  precision highp float;
  layout(location=0) in vec2 corner;   // x: 0 start / 1 end, y: -1 / 1 side
  layout(location=1) in vec3 a;
  layout(location=2) in vec3 b;
  layout(location=3) in uvec4 attr;    // tool, feature, part, -
  uniform mat4 viewProj;
  uniform vec3 eye;
  uniform float radius;
  uniform int mode;                    // 0 filament colour, 1 feature
  uniform vec3 palette[64];
  uniform vec4 tint;                   // a > 0: draw everything in this colour
  uniform uint excl[8];                // bit per part: skipped (Klipper exclude_object)
  uniform uint selected;               // highlighted part (0 = none)
  uniform uint hideFeat[8];            // "Model only": bit per feature to leave out
  uniform int hideNoPart;              // ... and segments outside every labelled part
  uniform int hideOn;
  out vec3 vCol; out float vSide; out vec3 vN; out vec3 vV;
  flat out int vFlag;                  // 0 normal, 1 skipped part, 2 selected part
  void main() {
    if (hideOn == 1 && (((hideFeat[attr.y >> 5u] >> (attr.y & 31u)) & 1u) == 1u || (hideNoPart == 1 && attr.z == 0u))) {
      gl_Position = vec4(2.0, 2.0, 2.0, 1.0); // outside the view: not drawn
      vCol = vec3(0.0); vSide = 0.0; vN = vec3(0.0); vV = vec3(0.0); vFlag = 0;
      return;
    }
    vec3 d = b - a;
    float len = length(d);
    vec3 dir = len > 1e-6 ? d / len : vec3(1.0, 0.0, 0.0);
    vec3 p = mix(a, b, corner.x) + dir * radius * (corner.x * 2.0 - 1.0) * 0.9;
    vec3 v = normalize(eye - p);
    vec3 n = cross(dir, v);
    float nl = length(n);
    n = nl > 1e-4 ? n / nl : vec3(0.0, 0.0, 1.0);
    p += n * radius * corner.y;
    gl_Position = viewProj * vec4(p, 1.0);
    int idx = mode == 0 ? int(min(attr.x, 31u)) : 32 + int(min(attr.y, 31u));
    vCol = tint.a > 0.0 ? tint.rgb : palette[idx];
    uint obj = attr.z;
    vFlag = 0;
    if (obj > 0u && ((excl[obj >> 5u] >> (obj & 31u)) & 1u) == 1u) { vFlag = 1; vCol = mix(vCol, vec3(0.95, 0.25, 0.25), 0.75); }
    if (obj > 0u && obj == selected) { vFlag = 2; vCol = mix(vCol, vec3(0.13, 0.72, 0.81), 0.6); }
    vSide = corner.y; vN = n; vV = v;
  }`;

  const FS = `#version 300 es
  precision mediump float;
  in vec3 vCol; in float vSide; in vec3 vN; in vec3 vV;
  flat in int vFlag;
  uniform float alpha;
  out vec4 color;
  void main() {
    float s = vSide;
    float h = sqrt(max(0.0, 1.0 - s * s));
    vec3 N = normalize(vN * s + vV * h);
    vec3 L = normalize(vec3(-0.35, -0.55, 0.85));
    float diff = max(dot(N, L), 0.0);
    vec3 H = normalize(L + vV);
    float spec = pow(max(dot(N, H), 0.0), 40.0) * 0.25;
    vec3 c = vCol * (0.38 + 0.62 * diff) + spec;
    color = vec4(c, alpha < 1.0 && vFlag > 0 ? min(1.0, alpha * 4.0) : alpha);
  }`;

  const LINE_VS = `#version 300 es
  layout(location=0) in vec3 p;
  uniform mat4 viewProj;
  void main() { gl_Position = viewProj * vec4(p, 1.0); }`;
  const LINE_FS = `#version 300 es
  precision mediump float;
  uniform vec4 col;
  out vec4 color;
  void main() { color = col; }`;

  function compile(gl, vs, fs) {
    const prog = gl.createProgram();
    [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]].forEach(([type, src]) => {
      const sh = gl.createShader(type);
      gl.shaderSource(sh, src);
      gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh));
      gl.attachShader(prog, sh);
    });
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
    return prog;
  }

  // ---- tiny matrix helpers (column-major) ------------------------------------------------------
  function perspective(fovy, aspect, near, far) {
    const f = 1 / Math.tan(fovy / 2), nf = 1 / (near - far);
    return [f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0];
  }
  function lookAt(eye, target, up) {
    let zx = eye[0] - target[0], zy = eye[1] - target[1], zz = eye[2] - target[2];
    let l = Math.hypot(zx, zy, zz) || 1; zx /= l; zy /= l; zz /= l;
    let xx = up[1] * zz - up[2] * zy, xy = up[2] * zx - up[0] * zz, xz = up[0] * zy - up[1] * zx;
    l = Math.hypot(xx, xy, xz) || 1; xx /= l; xy /= l; xz /= l;
    const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
    return [xx, yx, zx, 0, xy, yy, zy, 0, xz, yz, zz, 0,
      -(xx * eye[0] + xy * eye[1] + xz * eye[2]), -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
      -(zx * eye[0] + zy * eye[1] + zz * eye[2]), 1];
  }
  function mul(a, b) {
    const o = new Array(16);
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
      o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
    }
    return o;
  }

  function hexRgb(hex) {
    const m = /^#?([0-9a-f]{6})$/i.exec(hex || "");
    if (!m) return null;
    const n = parseInt(m[1], 16);
    return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
  }

  // Colours for slicer feature names (Orca, Prusa, Cura, Creality Print spellings).
  const FEATURE_COLOURS = [
    [/outer|external perimeter|wall-outer/i, "#FF8A3D"],
    [/inner|perimeter|wall/i, "#FFD166"],
    [/overhang/i, "#4361EE"],
    [/top/i, "#EF476F"],
    [/bottom|solid/i, "#B5179E"],
    [/bridge/i, "#4CC9F0"],
    [/sparse|infill|fill/i, "#9B2226"],
    [/gap/i, "#FFFFFF"],
    [/skirt|brim/i, "#06D6A0"],
    [/support.*(interface|transition)/i, "#2A9D8F"],
    [/support/i, "#52B788"],
    [/prime|tower|wipe/i, "#ADB5BD"],
    [/iron/i, "#F28482"],
  ];
  function featureColour(name) {
    for (const [re, hex] of FEATURE_COLOURS) if (re.test(name)) return hex;
    return "#8D99AE";
  }

  // Fallback colours for tools without a colour in the file.
  const TOOL_FALLBACK = ["#22B8CF", "#F4A261", "#E76F51", "#8AC926", "#B388EB", "#FFCA3A", "#FF595E", "#6A4C93"];

  function GcodeView(canvas) {
    const gl = canvas.getContext("webgl2", { antialias: true, alpha: false, preserveDrawingBuffer: false });
    if (!gl) throw new Error("This browser can't show 3D (no WebGL2).");
    const prog = compile(gl, VS, FS);
    const lineProg = compile(gl, LINE_VS, LINE_FS);
    const U = {};
    ["viewProj", "eye", "radius", "mode", "palette", "tint", "alpha", "excl", "selected", "hideFeat", "hideNoPart", "hideOn"].forEach((k) => (U[k] = gl.getUniformLocation(prog, k)));
    const LU = { viewProj: gl.getUniformLocation(lineProg, "viewProj"), col: gl.getUniformLocation(lineProg, "col") };

    const quad = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, quad);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, -1, 0, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);

    const segVao = gl.createVertexArray();
    const posBuf = gl.createBuffer(), attrBuf = gl.createBuffer();
    const markVao = gl.createVertexArray();
    const markPos = gl.createBuffer(), markAttr = gl.createBuffer();
    [[segVao, posBuf, attrBuf], [markVao, markPos, markAttr]].forEach(([vao]) => {
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, quad);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
      for (let i = 1; i <= 3; i++) { gl.enableVertexAttribArray(i); gl.vertexAttribDivisor(i, 1); }
    });
    gl.bindVertexArray(markVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, markAttr);
    gl.bufferData(gl.ARRAY_BUFFER, new Uint8Array([0, 0, 0, 0]), gl.STATIC_DRAW);
    gl.bindVertexArray(null);

    const bedVao = gl.createVertexArray();
    const bedBuf = gl.createBuffer();
    let bedGrid = 0, bedEdge = 0;

    const st = {
      data: null, n: 0,
      end: 0,          // segments [0, end) drawn solid
      ghostTo: 0,      // segments [end, ghostTo) drawn as a faint ghost (live: what's still to print)
      mode: 0,
      palette: new Float32Array(64 * 3),
      marker: null,
      excl: new Uint32Array(8),
      hideFeat: new Uint32Array(8),
      hideNoPart: 0,
      modelOnly: false,
      selected: 0,
      onPick: null,
      yaw: -Math.PI / 4, pitch: 0.62, dist: 300, target: [0, 0, 0],
      radius: 0.21,
      dirty: true,
    };

    function bindSegs(vao, pBuf, aBuf, first) {
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, pBuf);
      gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 24, first * 24);
      gl.vertexAttribPointer(2, 3, gl.FLOAT, false, 24, first * 24 + 12);
      gl.bindBuffer(gl.ARRAY_BUFFER, aBuf);
      gl.vertexAttribIPointer(3, 4, gl.UNSIGNED_BYTE, 0, first * 4);
    }

    function setPalette() {
      const d = st.data;
      for (let t = 0; t < 32; t++) {
        const rgb = (d && hexRgb(d.colours[t])) || hexRgb(TOOL_FALLBACK[t % TOOL_FALLBACK.length]);
        // a near-black filament would vanish on the dark background: lift it a little
        const lift = Math.max(0, 0.16 - Math.max(rgb[0], rgb[1], rgb[2]));
        st.palette.set([rgb[0] + lift, rgb[1] + lift, rgb[2] + lift], t * 3);
      }
      const feats = (d && d.features) || [];
      for (let f = 0; f < 32; f++) st.palette.set(hexRgb(featureColour(feats[f] || "")), (32 + f) * 3);
    }

    function buildBed() {
      const d = st.data;
      let bx0, by0, bx1, by1;
      if (d && d.bed) [bx0, by0, bx1, by1] = d.bed;
      else if (d && d.bounds) {
        const pad = 20;
        bx0 = Math.floor((d.bounds.min[0] - pad) / 10) * 10; by0 = Math.floor((d.bounds.min[1] - pad) / 10) * 10;
        bx1 = Math.ceil((d.bounds.max[0] + pad) / 10) * 10; by1 = Math.ceil((d.bounds.max[1] + pad) / 10) * 10;
      } else { bx0 = 0; by0 = 0; bx1 = 260; by1 = 260; }
      st.bedRect = [bx0, by0, bx1, by1];
      const pts = [];
      const step = 10;
      for (let x = Math.ceil(bx0 / step) * step; x <= bx1 + 1e-6; x += step) pts.push(x, by0, 0, x, by1, 0);
      for (let y = Math.ceil(by0 / step) * step; y <= by1 + 1e-6; y += step) pts.push(bx0, y, 0, bx1, y, 0);
      bedGrid = pts.length / 3;
      pts.push(bx0, by0, 0, bx1, by0, 0, bx1, by0, 0, bx1, by1, 0, bx1, by1, 0, bx0, by1, 0, bx0, by1, 0, bx0, by0, 0);
      bedEdge = 8;
      gl.bindVertexArray(bedVao);
      gl.bindBuffer(gl.ARRAY_BUFFER, bedBuf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(pts), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
      gl.bindVertexArray(null);
    }

    function setData(data) {
      st.data = data;
      st.n = data ? data.n : 0;
      st.end = st.n;
      st.ghostTo = st.n;
      st.excl.fill(0);
      st.selected = 0;
      st.radius = data ? Math.min(data.lineWidth, Math.max(data.layerHeight * 2.2, 0.25)) / 2 : 0.21;
      gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
      gl.bufferData(gl.ARRAY_BUFFER, data ? data.pos : new Float32Array(6), gl.STATIC_DRAW);
      gl.bindBuffer(gl.ARRAY_BUFFER, attrBuf);
      gl.bufferData(gl.ARRAY_BUFFER, data ? data.attr : new Uint8Array(4), gl.STATIC_DRAW);
      st.model = modelBounds(data);
      computeHide();
      setPalette();
      buildBed();
      view("iso");
    }

    // Which segments to show: [0, end) solid, [end, ghostTo) as a ghost.
    function setRange(end, ghostTo) {
      st.end = Math.max(0, Math.min(st.n, end | 0));
      st.ghostTo = Math.max(st.end, Math.min(st.n, (ghostTo === undefined ? st.end : ghostTo) | 0));
      redraw();
    }

    function setMode(mode) { st.mode = mode === "feature" ? 1 : 0; redraw(); }

    // "Model only": leave out what isn't the model - start gcode / purge line, prime tower, wipes, skirt, brim,
    // supports - by the file's ;TYPE: names, and (when the file labels its parts) anything outside a part.
    const NOT_MODEL = /skirt|brim|prime|tower|wipe|purge|support|custom/i;
    function computeHide() {
      const d = st.data;
      st.hideFeat.fill(0);
      st.hideNoPart = 0;
      if (!d) return;
      const feats = d.features || [];
      feats.forEach((name, i) => {
        if (i >= 256) return;
        if (NOT_MODEL.test(name) || (i === 0 && feats.length > 1)) st.hideFeat[i >> 5] |= 1 << (i & 31);
      });
      st.hideNoPart = d.objects && d.objects.length > 1 ? 1 : 0;
    }
    function setModelOnly(on) { st.modelOnly = !!on; redraw(); }

    // Parts (indexes into data.objects): which are skipped, which one is highlighted.
    function setParts(excluded, selected) {
      st.excl.fill(0);
      (excluded || []).forEach((i) => { if (i > 0 && i < 256) st.excl[i >> 5] |= 1 << (i & 31); });
      st.selected = selected > 0 && selected < 256 ? selected : 0;
      redraw();
    }

    // The labelled part under a screen point (canvas client coords): nearest box the view ray hits, or 0.
    function pick(cx, cy) {
      const d = st.data;
      if (!d || !d.objects) return 0;
      const rect = canvas.getBoundingClientRect();
      const nx = ((cx - rect.left) / rect.width) * 2 - 1, ny = 1 - ((cy - rect.top) / rect.height) * 2;
      const eye = eyePos();
      let f = [st.target[0] - eye[0], st.target[1] - eye[1], st.target[2] - eye[2]];
      const fl = Math.hypot(f[0], f[1], f[2]); f = f.map((v) => v / fl);
      let r = [f[1], -f[0], 0];
      const rl = Math.hypot(r[0], r[1]) || 1; r = r.map((v) => v / rl);
      const u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]];
      const t = Math.tan(0.35), aspect = rect.width / rect.height;
      const dir = [0, 1, 2].map((k) => f[k] + r[k] * nx * t * aspect + u[k] * ny * t);
      let best = 0, bestT = Infinity;
      const pad = st.radius * 2;
      for (let i = 1; i < d.objects.length; i++) {
        const o = d.objects[i];
        if (!o || !isFinite(o.min[0])) continue;
        let t0 = 0, t1 = Infinity, hit = true;
        for (let k = 0; k < 3 && hit; k++) {
          const lo = o.min[k] - pad, hi = o.max[k] + pad;
          if (Math.abs(dir[k]) < 1e-9) { if (eye[k] < lo || eye[k] > hi) hit = false; continue; }
          let a = (lo - eye[k]) / dir[k], b = (hi - eye[k]) / dir[k];
          if (a > b) [a, b] = [b, a];
          t0 = Math.max(t0, a); t1 = Math.min(t1, b);
          if (t0 > t1) hit = false;
        }
        if (hit && t0 < bestT) { bestT = t0; best = i; }
      }
      return best;
    }

    // Nozzle marker at [x, y, z] (or null).
    function setMarker(p) {
      st.marker = p ? p.slice() : null;
      if (p) {
        gl.bindBuffer(gl.ARRAY_BUFFER, markPos);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([p[0], p[1], p[2] + 0.4, p[0], p[1], p[2] + 9]), gl.DYNAMIC_DRAW);
      }
      redraw();
    }

    // The model's box without the first layer (purge line, skirt), when there is more than one layer.
    function modelBounds(d) {
      if (!d || !d.bounds) return null;
      const from = d.layerStart.length > 2 ? d.layerStart[1] : 0;
      if (from === 0 || from >= d.n) return d.bounds;
      const mn = [Infinity, Infinity, d.bounds.min[2]], mx = [-Infinity, -Infinity, d.bounds.max[2]];
      const p = d.pos;
      for (let i = from * 6; i < d.n * 6; i += 3) {
        if (p[i] < mn[0]) mn[0] = p[i]; if (p[i] > mx[0]) mx[0] = p[i];
        if (p[i + 1] < mn[1]) mn[1] = p[i + 1]; if (p[i + 1] > mx[1]) mx[1] = p[i + 1];
      }
      return { min: mn, max: mx };
    }

    function fit() {
      const b = st.model || { min: [st.bedRect[0], st.bedRect[1], 0], max: [st.bedRect[2], st.bedRect[3], 10] };
      st.target = [(b.min[0] + b.max[0]) / 2, (b.min[1] + b.max[1]) / 2, (b.min[2] + b.max[2]) / 3];
      const size = Math.max(b.max[0] - b.min[0], b.max[1] - b.min[1], b.max[2] - b.min[2], 20);
      const aspect = canvas.clientWidth && canvas.clientHeight ? canvas.clientWidth / canvas.clientHeight : 1;
      st.dist = (size * 1.7) / Math.min(1, Math.max(0.4, aspect));
    }

    function view(name) {
      fit();
      if (name === "top") { st.yaw = -Math.PI / 2; st.pitch = 1.5607; }
      else if (name === "front") { st.yaw = -Math.PI / 2; st.pitch = 0.08; }
      else { st.yaw = -Math.PI / 3; st.pitch = 0.6; }
      redraw();
    }

    function eyePos() {
      const cp = Math.cos(st.pitch);
      return [st.target[0] + st.dist * cp * Math.cos(st.yaw), st.target[1] + st.dist * cp * Math.sin(st.yaw),
        st.target[2] + st.dist * Math.sin(st.pitch)];
    }

    function resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = Math.max(1, Math.round(canvas.clientWidth * dpr)), h = Math.max(1, Math.round(canvas.clientHeight * dpr));
      if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    }

    function draw() {
      st.dirty = false;
      raf = 0;
      resize();
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.clearColor(0.067, 0.075, 0.09, 1);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      const eye = eyePos();
      const aspect = canvas.width / canvas.height;
      const near = Math.max(0.5, st.dist / 200), far = st.dist * 20 + 2000;
      const vp = mul(perspective(0.7, aspect, near, far), lookAt(eye, st.target, [0, 0, 1]));

      gl.enable(gl.DEPTH_TEST);
      gl.disable(gl.BLEND);
      gl.depthMask(true);
      // bed
      gl.useProgram(lineProg);
      gl.uniformMatrix4fv(LU.viewProj, false, vp);
      gl.bindVertexArray(bedVao);
      gl.uniform4f(LU.col, 0.2, 0.22, 0.26, 1);
      gl.drawArrays(gl.LINES, 0, bedGrid);
      gl.uniform4f(LU.col, 0.35, 0.38, 0.45, 1);
      gl.drawArrays(gl.LINES, bedGrid, bedEdge);

      gl.useProgram(prog);
      gl.uniformMatrix4fv(U.viewProj, false, vp);
      gl.uniform3fv(U.eye, eye);
      gl.uniform1f(U.radius, st.radius);
      gl.uniform1i(U.mode, st.mode);
      gl.uniform3fv(U.palette, st.palette);
      gl.uniform4f(U.tint, 0, 0, 0, 0);
      gl.uniform1f(U.alpha, 1);
      gl.uniform1uiv(U.excl, st.excl);
      gl.uniform1ui(U.selected, st.selected);
      gl.uniform1uiv(U.hideFeat, st.hideFeat);
      gl.uniform1i(U.hideNoPart, st.hideNoPart);
      gl.uniform1i(U.hideOn, st.modelOnly ? 1 : 0);
      if (st.end > 0) {
        bindSegs(segVao, posBuf, attrBuf, 0);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, st.end);
      }
      if (st.marker) {
        gl.uniform1f(U.radius, 0.9);
        gl.uniform4f(U.tint, 1, 1, 1, 1);
        gl.uniform1ui(U.selected, 0);
        gl.uniform1i(U.hideOn, 0);
        bindSegs(markVao, markPos, markAttr, 0);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, 1);
        gl.uniform1f(U.radius, st.radius);
        gl.uniform1ui(U.selected, st.selected);
        gl.uniform1i(U.hideOn, st.modelOnly ? 1 : 0);
      }
      if (st.ghostTo > st.end) {
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
        gl.depthMask(false);
        gl.uniform4f(U.tint, 0.6, 0.65, 0.72, 1);
        gl.uniform1f(U.alpha, 0.07);
        bindSegs(segVao, posBuf, attrBuf, st.end);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, st.ghostTo - st.end);
        gl.depthMask(true);
      }
      gl.bindVertexArray(null);
    }

    let raf = 0;
    function redraw() {
      st.dirty = true;
      if (!raf) raf = requestAnimationFrame(draw);
    }

    // ---- mouse / touch: drag = turn, right-drag or two fingers = move, wheel or pinch = zoom ---------
    const pointers = new Map();
    let lastPinch = 0, lastMid = null;
    function pan(dx, dy) {
      const s = st.dist * 0.0016 * (Math.min(window.devicePixelRatio || 1, 2));
      const cy = Math.cos(st.yaw), sy = Math.sin(st.yaw), sp = Math.sin(st.pitch), cp = Math.cos(st.pitch);
      // camera right = (-sin yaw, cos yaw, 0), camera up = (-cos yaw sin pitch, -sin yaw sin pitch, cos pitch)
      st.target[0] += (sy * dx - cy * sp * dy) * s;
      st.target[1] += (-cy * dx - sy * sp * dy) * s;
      st.target[2] += cp * dy * s;
      redraw();
    }
    function zoom(f) {
      st.dist = Math.max(5, Math.min(5000, st.dist * f));
      redraw();
    }
    canvas.addEventListener("contextmenu", (e) => e.preventDefault());
    let tap = null;
    canvas.addEventListener("pointerdown", (e) => {
      canvas.setPointerCapture(e.pointerId);
      tap = pointers.size === 0 && e.button === 0 ? { x: e.clientX, y: e.clientY } : null;
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY, button: e.button, shift: e.shiftKey });
      lastPinch = 0; lastMid = null;
    });
    canvas.addEventListener("pointermove", (e) => {
      const p = pointers.get(e.pointerId);
      if (!p) return;
      const dx = e.clientX - p.x, dy = e.clientY - p.y;
      if (tap && Math.hypot(e.clientX - tap.x, e.clientY - tap.y) > 6) tap = null;
      p.x = e.clientX; p.y = e.clientY;
      if (pointers.size >= 2) {
        tap = null;
        const [p1, p2] = [...pointers.values()];
        const d = Math.hypot(p1.x - p2.x, p1.y - p2.y);
        const mid = [(p1.x + p2.x) / 2, (p1.y + p2.y) / 2];
        if (lastPinch) zoom(lastPinch / Math.max(d, 1));
        if (lastMid) pan(mid[0] - lastMid[0], mid[1] - lastMid[1]);
        lastPinch = d; lastMid = mid;
        return;
      }
      if (p.button === 2 || p.button === 1 || p.shift) pan(dx, dy);
      else {
        st.yaw -= dx * 0.008;
        st.pitch = Math.max(-1.4, Math.min(1.5607, st.pitch + dy * 0.008));
        redraw();
      }
    });
    const up = (e) => { pointers.delete(e.pointerId); lastPinch = 0; lastMid = null; };
    canvas.addEventListener("pointerup", (e) => {
      const wasTap = tap && pointers.size === 1;
      up(e);
      if (wasTap && st.onPick) st.onPick(pick(e.clientX, e.clientY));
      tap = null;
    });
    canvas.addEventListener("pointercancel", up);
    canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      zoom(Math.exp(Math.max(-1, Math.min(1, e.deltaY * 0.0015))));
    }, { passive: false });

    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(redraw) : null;
    if (ro) ro.observe(canvas); else window.addEventListener("resize", redraw);

    function destroy() {
      if (ro) ro.disconnect();
      [posBuf, attrBuf, markPos, markAttr, bedBuf, quad].forEach((b) => gl.deleteBuffer(b));
    }

    buildBed();
    redraw();
    function onPick(fn) { st.onPick = fn; }

    return { setData, setRange, setMode, setMarker, setParts, setModelOnly, pick, onPick, view, redraw, destroy, featureColour,
      state: st };
  }

  GcodeView.featureColour = featureColour;
  window.GcodeView = GcodeView;
})();
