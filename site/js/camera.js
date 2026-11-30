// Camera player (shown in an iframe on the dashboard, SPEC 16.8).
// Our own small MSE player for go2rtc's WebSocket API (<base>/api/ws?src=<stream>): it asks for fMP4 ("mse"),
// appends every fragment to a SourceBuffer and keeps the picture at the live edge.
//
// It used to be go2rtc's VideoRTC (<base>/video-rtc.js). That player's MSE code (go2rtc 1.9.x) only jumps when the
// playhead falls more than 5 s behind and otherwise sets playbackRate = gap (down to 0.1x). The K2's WebRTC feed
// drops frames, which leaves holes in the buffered ranges; the video then sat at a hole, our watchdog reconnected
// it after 10 s and the next connection showed one frame - about 0.1 frames per second. This player never slows
// below 1x, steps over holes at once, and skips to the live edge when it lags.
//
// Add ?debug to camera.html for a stats line (decoded fps, lag, jumps, reconnects).
import './api.js';

const cam = document.getElementById('cam');
const DEBUG = new URLSearchParams(location.search).has('debug');

// Video only (the K2 has no audio). go2rtc picks the first one the stream can be sent as.
const CODECS = [
  'avc1.640029', // H.264 high 4.1
  'avc1.64002A', // H.264 high 4.2
  'avc1.640033', // H.264 high 5.1
  'hvc1.1.6.L153.B0', // H.265 main 5.1
];
const MAX_LAG = 1.5; // s behind the newest frame before jumping to it
const CATCH_UP_LAG = 0.5; // s behind: play a little faster (not on Safari, it stutters)
const KEEP_BEHIND = 10; // s of played video kept in the buffer
const START_TIMEOUT = 45000; // the K2's WebRTC handshake can take 10+ s
const DATA_TIMEOUT = 8000; // no fragments for this long after it started: reconnect
const STUCK_TIMEOUT = 3000; // playhead not moving while data arrives: jump to live

function note(text) {
  let n = document.getElementById('cam-note');
  if (!n) {
    n = document.createElement('div');
    n.id = 'cam-note';
    n.style.cssText =
      'position:absolute;inset:0;display:flex;align-items:center;justify-content:center;' +
      'color:#9aa1ad;font:14px system-ui,sans-serif;text-align:center;padding:12px;pointer-events:none';
    cam.append(n);
  }
  n.textContent = text;
  n.hidden = !text;
}

function concat(parts) {
  if (parts.length === 1) return parts[0];
  let size = 0;
  for (const p of parts) size += p.byteLength;
  const out = new Uint8Array(size);
  let at = 0;
  for (const p of parts) {
    out.set(new Uint8Array(p), at);
    at += p.byteLength;
  }
  return out;
}

export function startPlayer(wsUrl) {
  const MS = window.ManagedMediaSource || window.MediaSource;
  if (!MS) {
    note("Camera: this browser can't play the stream (no MediaSource).");
    return null;
  }
  const webkit = /^((?!chrome|android).)*safari/i.test(navigator.userAgent);

  const video = document.createElement('video');
  video.muted = true;
  video.autoplay = true;
  video.playsInline = true;
  video.controls = false;
  video.disableRemotePlayback = true;
  video.style.cssText = 'display:block;width:100%;height:100%;object-fit:contain;background:#000';
  cam.append(video);

  const st = {
    gen: 0, ws: null, ms: null, sb: null, queue: [],
    started: false, connectAt: 0, lastData: 0, lastT: -1, lastMove: 0,
    jumps: 0, reconnects: 0, fragments: 0, error: '',
  };

  function jump(to) {
    st.jumps += 1;
    if (DEBUG) console.log('jump', video.currentTime.toFixed(3), '->', to.toFixed(3));
    video.currentTime = to;
  }

  // Keep the playhead inside the buffered video and near its newest frame.
  function chase() {
    const sb = st.sb;
    if (!sb || st.ms.readyState !== 'open') return;
    let r;
    try { r = sb.buffered; } catch (e) { return; }
    if (!r.length) return;
    const last = r.length - 1;
    const end = r.end(last);
    const t = video.currentTime;
    if (!video.seeking) {
      if (end - t > MAX_LAG) {
        // Far behind (tab was hidden, network burst): go straight to live.
        jump(Math.max(r.start(last), end - 0.2));
      } else {
        // Before the first range, or at the end of a range with a hole after it: step to the next one.
        for (let i = 0; i < r.length; i++) {
          if (t < r.start(i)) { jump(r.start(i)); break; }
          if (t < r.end(i)) {
            if (i < last && r.end(i) - t < 0.1) jump(r.start(i + 1));
            break;
          }
        }
      }
    }
    if (!webkit) {
      const rate = end - video.currentTime > CATCH_UP_LAG ? 1.1 : 1;
      if (video.playbackRate !== rate) video.playbackRate = rate;
    }
    if (video.paused) video.play().catch(() => {});
  }

  // Drop video we played long ago. Returns true when a remove started (updateend comes back here).
  function trim() {
    const sb = st.sb;
    const r = sb.buffered;
    if (!r.length) return false;
    const cutoff = Math.min(video.currentTime, r.end(r.length - 1)) - KEEP_BEHIND;
    if (cutoff - r.start(0) > 2) {
      sb.remove(r.start(0), cutoff);
      return true;
    }
    return false;
  }

  function pump() {
    const sb = st.sb;
    if (!sb || sb.updating || st.ms.readyState !== 'open') return;
    try {
      if (trim()) return;
      if (!st.queue.length) {
        chase();
        return;
      }
      const data = concat(st.queue);
      st.queue = [];
      try {
        sb.appendBuffer(data);
      } catch (e) {
        if (e.name !== 'QuotaExceededError') throw e;
        const r = sb.buffered;
        if (!r.length) throw e;
        st.queue.unshift(data);
        sb.remove(r.start(0), Math.max(r.start(0) + 1, video.currentTime - 2));
      }
    } catch (e) {
      reconnect('Camera: ' + (e && e.message ? e.message : e) + ' - reconnecting…');
    }
  }

  function close() {
    if (st.ws) {
      st.ws.onopen = st.ws.onmessage = st.ws.onclose = st.ws.onerror = null;
      try { st.ws.close(); } catch (e) { /* already closed */ }
    }
    st.ws = null;
    st.sb = null;
    st.ms = null;
    st.queue = [];
  }

  function connect() {
    close();
    const gen = ++st.gen;
    st.started = false;
    st.connectAt = Date.now();
    st.lastData = 0;
    st.lastT = -1;
    st.lastMove = Date.now();

    const ms = new MS();
    st.ms = ms;
    if (MS === window.ManagedMediaSource) {
      video.removeAttribute('src');
      video.srcObject = ms;
    } else {
      video.srcObject = null;
      video.src = URL.createObjectURL(ms);
    }
    ms.addEventListener('sourceopen', () => {
      if (gen !== st.gen) return;
      if (video.src && video.src.startsWith('blob:')) URL.revokeObjectURL(video.src);
      const ws = new WebSocket(wsUrl);
      st.ws = ws;
      ws.binaryType = 'arraybuffer';
      ws.onopen = () => {
        const codecs = CODECS.filter((c) => MS.isTypeSupported('video/mp4; codecs="' + c + '"')).join();
        ws.send(JSON.stringify({ type: 'mse', value: codecs }));
      };
      ws.onmessage = (ev) => {
        if (gen !== st.gen) return;
        if (typeof ev.data === 'string') {
          let msg;
          try { msg = JSON.parse(ev.data); } catch (e) { return; }
          if (msg.type === 'mse' && !st.sb) {
            try {
              st.sb = ms.addSourceBuffer(msg.value);
              st.sb.mode = 'segments';
              st.sb.addEventListener('updateend', pump);
              st.sb.addEventListener('error', () => reconnect('Camera: decode error - reconnecting…'));
            } catch (e) {
              reconnect("Camera: this browser can't play " + msg.value);
            }
          } else if (msg.type === 'error') {
            st.error = String(msg.value || 'error');
            note('Camera: ' + st.error);
          }
          return;
        }
        st.lastData = Date.now();
        st.fragments += 1;
        st.queue.push(ev.data);
        pump();
      };
      ws.onclose = () => {
        if (gen !== st.gen) return;
        // Let the go2rtc/K2 side settle before the next try.
        setTimeout(() => { if (gen === st.gen) reconnect('Camera disconnected - reconnecting…'); }, 2000);
      };
    }, { once: true });
  }

  function reconnect(text) {
    st.reconnects += 1;
    note(text || 'Reconnecting to the camera…');
    connect();
  }

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) chase();
  });

  let dbg = null;
  let lastFrames = 0;
  if (DEBUG) {
    dbg = document.createElement('div');
    dbg.id = 'cam-debug';
    dbg.style.cssText =
      'position:absolute;left:6px;bottom:6px;color:#fff;background:rgba(0,0,0,.6);' +
      'font:12px ui-monospace,monospace;padding:2px 6px;border-radius:4px;pointer-events:none';
    cam.append(dbg);
  }

  setInterval(() => {
    const now = Date.now();
    const t = video.currentTime;
    if (t !== st.lastT) {
      st.lastT = t;
      st.lastMove = now;
      if (t > 0 && !st.started && !video.paused) {
        st.started = true;
        st.error = '';
        note('');
      }
    }
    if (!st.started) {
      if (now - st.connectAt > START_TIMEOUT) reconnect('Still connecting to the camera…');
    } else if (now - (st.lastData || st.connectAt) > DATA_TIMEOUT) {
      reconnect('Camera stopped sending - reconnecting…');
    } else if (now - st.lastMove > STUCK_TIMEOUT && st.sb && !st.sb.updating) {
      // Data keeps coming but the picture is stuck: jump to the newest frame instead of reconnecting.
      const r = st.sb.buffered;
      if (r.length) jump(Math.max(r.start(r.length - 1), r.end(r.length - 1) - 0.2));
      st.lastMove = now;
    }
    chase();

    if (dbg) {
      const q = video.getVideoPlaybackQuality ? video.getVideoPlaybackQuality() : null;
      const frames = q ? q.totalVideoFrames : 0;
      let lag = 0;
      try {
        const r = st.sb && st.sb.buffered;
        if (r && r.length) lag = r.end(r.length - 1) - video.currentTime;
      } catch (e) { /* source buffer gone */ }
      dbg.textContent =
        `${frames - lastFrames} fps · lag ${lag.toFixed(2)} s · jumps ${st.jumps} · ` +
        `reconnects ${st.reconnects} · fragments ${st.fragments}`;
      lastFrames = frames;
    }
  }, 1000);

  connect();
  note('Connecting to the camera…');
  return { video, state: st };
}

(async () => {
  if (!cam) return;
  cam.style.position = 'relative';

  let printer;
  try {
    printer = await window.SS.api('/api/printer');
  } catch (e) {
    note('Camera: SpoolSync not reachable');
    return;
  }
  const base = String((printer && printer.camera_base) || '').replace(/\/$/, '');
  const stream = printer && printer.camera_stream;
  if (!base || !stream) {
    note('Camera not configured - set it in Settings.');
    return;
  }

  const url = new URL(base + '/api/ws?src=' + encodeURIComponent(stream), location.href);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  window.SS_CAMERA = startPlayer(url.toString());
})();
