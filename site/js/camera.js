// Camera player (shown in an iframe on the dashboard, SPEC 16.8).
// Our own small MSE player for go2rtc's WebSocket API (<base>/api/ws?src=<stream>): it asks for fMP4 ("mse"),
// appends every fragment to a SourceBuffer and keeps the picture at the live edge.
//
// It used to be go2rtc's VideoRTC (<base>/video-rtc.js). That player's MSE code (go2rtc 1.9.x) only jumps when the
// playhead falls more than 5 s behind and otherwise sets playbackRate = gap (down to 0.1x). The K2's WebRTC feed
// drops frames, and its frames' durations don't reach the next frame's timestamp, so Chrome kept only the
// keyframes (see "fMP4 timing fix" below) - about 0.1 frames per second. This player rewrites each frame's
// duration to the real step to the next frame, never slows below 1x, catches up by playing faster, steps over
// holes, and skips to the live edge only when far behind (seeks cost frames, so at most one per 2 s).
//
// WebRTC first (19 Dec 2026): go2rtc passes the K2's own WebRTC video straight on to the browser, which plays it
// through its jitter buffer like Creality Cloud does - smoother than repacking it as fMP4. The MSE player above is
// the fallback when WebRTC can't connect (e.g. away from home when go2rtc's port 8555 isn't reachable).
// ?mode=mse or ?mode=webrtc forces one.
//
// Add ?debug to camera.html for a stats line (mode, decoded fps, lag, jumps, reconnects).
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
const MAX_LAG = 3; // s behind the newest frame before jumping to it (seeking costs frames: catch up by speed first)
const CATCH_UP_LAG = 0.4; // s behind: play faster, up to 1.5x (not on Safari, it stutters)
const JUMP_GAP = 2000; // ms between two jumps at most once (a burst of seeks shows no frames at all)
const KEEP_BEHIND = 10; // s of played video kept in the buffer
const START_TIMEOUT = 45000; // the K2's WebRTC handshake can take 10+ s
const DATA_TIMEOUT = 8000; // no fragments for this long after it started: reconnect
const STUCK_TIMEOUT = 3000; // playhead not moving while data arrives: jump to live
const RTC_PLAY_TIMEOUT = 10000; // WebRTC answered but no picture this long after: fall back to MSE
const RTC_STALL = 8000; // WebRTC picture frozen this long after it started: reconnect
const PC_CONFIG = {
  bundlePolicy: 'max-bundle',
  iceServers: [{ urls: ['stun:stun.cloudflare.com:3478', 'stun:stun.l.google.com:19302'] }],
};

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

// --- fMP4 timing fix ---------------------------------------------------------------------------------------
// The K2's frames (through go2rtc) don't cover the time between them: a frame's duration is shorter than the
// step to the next frame's timestamp. Chrome's MSE then sees a "discontinuity" before every frame and throws
// away everything up to the next keyframe, so only keyframes were shown (0-0.1 fps). Before appending, we hold
// each one-frame fragment until the next arrives and set its duration to the real step between the two.

function boxes(dv, from, to) {
  const out = [];
  for (let at = from; at + 8 <= to;) {
    const size = dv.getUint32(at);
    if (size < 8 || at + size > to) return null;
    const type = String.fromCharCode(dv.getUint8(at + 4), dv.getUint8(at + 5), dv.getUint8(at + 6), dv.getUint8(at + 7));
    out.push({ type, at, end: at + size });
    at += size;
  }
  return out;
}

// For a fragment holding exactly one video frame: {dv, time (tfdt), durAt (offset of its duration field)}.
// null for anything else (init segment, several frames, no duration field we can rewrite).
export function frameInfo(buf) {
  const dv = new DataView(buf instanceof ArrayBuffer ? buf : buf.buffer, buf.byteOffset || 0, buf.byteLength);
  const top = boxes(dv, 0, dv.byteLength);
  if (!top) return null;
  const moofs = top.filter((b) => b.type === 'moof');
  if (moofs.length !== 1) return null;
  const moof = boxes(dv, moofs[0].at + 8, moofs[0].end);
  const trafs = moof ? moof.filter((b) => b.type === 'traf') : [];
  if (trafs.length !== 1) return null;
  const traf = boxes(dv, trafs[0].at + 8, trafs[0].end);
  if (!traf) return null;
  let time = null;
  let durAt = null;
  for (const b of traf) {
    const flags = dv.getUint32(b.at + 8) & 0xffffff;
    if (b.type === 'tfdt') {
      time = dv.getUint8(b.at + 8) === 1 ? Number(dv.getBigUint64(b.at + 12)) : dv.getUint32(b.at + 12);
    } else if (b.type === 'tfhd' && durAt === null && flags & 0x08) {
      durAt = b.at + 16 + (flags & 0x01 ? 8 : 0) + (flags & 0x02 ? 4 : 0);
    } else if (b.type === 'trun') {
      if (dv.getUint32(b.at + 12) !== 1) return null;
      if (flags & 0x100) durAt = b.at + 16 + (flags & 0x01 ? 4 : 0) + (flags & 0x04 ? 4 : 0);
    }
  }
  if (time === null || durAt === null) return null;
  return { dv, time, durAt };
}

// Returns a function(buffer) -> buffers to append now. Frames come out one step late with fixed durations.
export function makeRetimer() {
  let held = null; // {buf, info}
  let lastDur = 0;
  return function retime(buf) {
    const info = frameInfo(buf);
    if (!info) {
      // Init segment or something we don't touch: flush the held frame first, keep the order.
      const out = held ? [held.buf, buf] : [buf];
      held = null;
      return out;
    }
    const out = [];
    if (held) {
      const step = info.time - held.info.time;
      const dur = held.info.dv.getUint32(held.info.durAt);
      // A sane step (forward, under ~10 s at 90 kHz) wins; otherwise keep what the frame said.
      const fixed = step > 0 && step < 900000 ? step : (lastDur || dur);
      if (fixed !== dur) held.info.dv.setUint32(held.info.durAt, fixed);
      lastDur = fixed;
      out.push(held.buf);
    }
    held = { buf, info };
    return out;
  };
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

// mode: 'auto' (WebRTC, then MSE if it doesn't play), 'webrtc' or 'mse'.
export function startPlayer(wsUrl, mode = 'auto') {
  const MS = window.ManagedMediaSource || window.MediaSource;
  const hasRTC = typeof window.RTCPeerConnection === 'function';
  if (mode === 'auto') mode = hasRTC ? 'webrtc' : 'mse';
  const fallback = MS && hasRTC && mode === 'webrtc' && !/[?&]mode=webrtc/.test(location.search);
  if (mode === 'webrtc' && !hasRTC) mode = 'mse';
  if (mode === 'mse' && !MS) {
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
    mode, shown: 0, rtcFail: '', gen: 0, ws: null, ms: null, sb: null, queue: [], pc: null, answered: 0,
    retime: null,
    started: false, connectAt: 0, lastData: 0, lastT: -1, lastMove: 0,
    jumps: 0, why: {}, lastJump: 0, reconnects: 0, fragments: 0, error: '',
  };

  // Seek, at most once per JUMP_GAP. why = lag / hole / start / stuck (counted for ?debug).
  function jump(to, why) {
    const now = Date.now();
    if (now - st.lastJump < JUMP_GAP) return;
    st.lastJump = now;
    st.jumps += 1;
    st.why[why] = (st.why[why] || 0) + 1;
    if (DEBUG) console.log('jump', why, video.currentTime.toFixed(3), '->', to.toFixed(3));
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
        jump(Math.max(r.start(last), end - 0.3), 'lag');
      } else {
        // Before the first range, or at the end of a range with a hole after it: step to the next one.
        for (let i = 0; i < r.length; i++) {
          if (t < r.start(i)) { jump(r.start(i), i === 0 ? 'start' : 'hole'); break; }
          if (t < r.end(i)) {
            if (i < last && r.end(i) - t < 0.1) jump(r.start(i + 1), 'hole');
            break;
          }
        }
      }
    }
    if (!webkit) {
      // Catch up smoothly: 1x at the live edge, faster the further behind (steps of 0.1 so it rarely changes).
      const lag = end - video.currentTime;
      const rate = lag > CATCH_UP_LAG ? Math.min(1.5, Math.round((1 + (lag - CATCH_UP_LAG) * 0.4) * 10) / 10) || 1 : 1;
      if (Math.abs(video.playbackRate - rate) > 0.01) video.playbackRate = rate;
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
    if (st.pc) {
      st.pc.ontrack = st.pc.onicecandidate = st.pc.onconnectionstatechange = null;
      try { st.pc.close(); } catch (e) { /* already closed */ }
    }
    st.pc = null;
    st.answered = 0;
    if (st.ws) {
      st.ws.onopen = st.ws.onmessage = st.ws.onclose = st.ws.onerror = null;
      try { st.ws.close(); } catch (e) { /* already closed */ }
    }
    st.ws = null;
    st.sb = null;
    st.ms = null;
    st.queue = [];
  }

  // WebRTC through go2rtc's WebSocket: we send an offer for one recvonly video track, go2rtc answers and both
  // sides trickle ICE candidates (same messages as go2rtc's own video-rtc.js).
  function connectRTC(gen) {
    const pc = new RTCPeerConnection(PC_CONFIG);
    st.pc = pc;
    pc.addTransceiver('video', { direction: 'recvonly' });
    pc.ontrack = (ev) => {
      if (gen !== st.gen) return;
      try { ev.receiver.jitterBufferTarget = 150; } catch (e) { /* older browsers */ }
      video.removeAttribute('src');
      video.srcObject = ev.streams && ev.streams[0] ? ev.streams[0] : new MediaStream([ev.track]);
      video.play().catch(() => {});
    };
    pc.onconnectionstatechange = () => {
      if (gen !== st.gen) return;
      if (pc.connectionState === 'failed') rtcFailed('WebRTC connection failed');
    };
    const ws = new WebSocket(wsUrl);
    st.ws = ws;
    const send = (msg) => { if (ws.readyState === 1) ws.send(JSON.stringify(msg)); };
    pc.onicecandidate = (ev) => {
      if (gen !== st.gen) return;
      send({ type: 'webrtc/candidate', value: ev.candidate ? ev.candidate.candidate : '' });
    };
    ws.onopen = async () => {
      try {
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);
        if (gen === st.gen) send({ type: 'webrtc/offer', value: offer.sdp });
      } catch (e) {
        rtcFailed(String(e && e.message || e));
      }
    };
    ws.onmessage = (ev) => {
      if (gen !== st.gen || typeof ev.data !== 'string') return;
      let msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      if (msg.type === 'webrtc/answer') {
        st.answered = Date.now();
        pc.setRemoteDescription({ type: 'answer', sdp: msg.value }).catch((e) => rtcFailed(String(e.message || e)));
      } else if (msg.type === 'webrtc/candidate') {
        if (msg.value) pc.addIceCandidate({ candidate: msg.value, sdpMid: '0' }).catch(() => {});
      } else if (msg.type === 'error') {
        st.error = String(msg.value || 'error');
        if (st.error.indexOf('webrtc') >= 0) rtcFailed(st.error);
        else note('Camera: ' + st.error);
      }
    };
    ws.onclose = () => {
      if (gen !== st.gen || st.pc !== pc) return;
      // go2rtc keeps the socket for signalling only; once the picture runs it may close without harm.
      if (st.started && pc.connectionState === 'connected') return;
      setTimeout(() => { if (gen === st.gen) reconnect('Camera disconnected - reconnecting…'); }, 2000);
    };
  }

  // WebRTC didn't work here: use the MSE player for the rest of this page (unless WebRTC was forced).
  function rtcFailed(why) {
    if (st.mode !== 'webrtc') return;
    if (DEBUG) console.log('webrtc failed:', why);
    if (fallback && !st.started) {
      st.mode = 'mse';
      st.rtcFail = why;
      connect();
    } else {
      reconnect('Camera: ' + why + ' - reconnecting…');
    }
  }

  function connect() {
    close();
    const gen = ++st.gen;
    st.started = false;
    st.connectAt = Date.now();
    st.lastData = 0;
    st.retime = makeRetimer();
    st.lastT = st.mode === 'webrtc' ? st.shown : -1;
    st.lastMove = Date.now();
    if (st.mode === 'webrtc') {
      connectRTC(gen);
      return;
    }

    video.srcObject = null;
    const ms = new MS();
    st.ms = ms;
    if (MS === window.ManagedMediaSource) {
      video.removeAttribute('src');
      video.srcObject = ms;
    } else {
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
        for (const part of st.retime(ev.data)) st.queue.push(part);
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
    if (document.hidden) return;
    st.lastMove = Date.now(); // hidden tabs show no frames: don't count that as a stall
    if (st.answered) st.answered = Date.now();
    if (st.mode === 'mse') chase();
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

  // Frames actually shown. A WebRTC stream's currentTime keeps running when no frames come, so it uses this.
  if (video.requestVideoFrameCallback) {
    const onFrame = () => { st.shown += 1; video.requestVideoFrameCallback(onFrame); };
    video.requestVideoFrameCallback(onFrame);
  }
  const shownFrames = () => {
    if (video.requestVideoFrameCallback) return st.shown;
    const q = video.getVideoPlaybackQuality ? video.getVideoPlaybackQuality() : null;
    return q ? q.totalVideoFrames : video.currentTime;
  };

  setInterval(() => {
    const now = Date.now();
    const t = st.mode === 'webrtc' ? shownFrames() : video.currentTime;
    if (st.mode === 'webrtc' && video.paused && video.srcObject) video.play().catch(() => {});
    if (t !== st.lastT) {
      st.lastT = t;
      st.lastMove = now;
      if (t > 0 && !st.started && !video.paused) {
        st.started = true;
        st.error = '';
        note('');
      }
    }
    if (st.mode === 'webrtc') {
      if (document.hidden) {
        // no frames are shown in a hidden tab: judge nothing until it's visible again
      } else if (!st.started) {
        if (st.answered && now - st.answered > RTC_PLAY_TIMEOUT) rtcFailed('no WebRTC picture');
        else if (now - st.connectAt > START_TIMEOUT) rtcFailed('WebRTC did not start');
      } else if (now - st.lastMove > RTC_STALL) {
        reconnect('Camera stopped sending - reconnecting…');
      }
    } else if (!st.started) {
      if (now - st.connectAt > START_TIMEOUT) reconnect('Still connecting to the camera…');
    } else if (now - (st.lastData || st.connectAt) > DATA_TIMEOUT) {
      reconnect('Camera stopped sending - reconnecting…');
    } else if (now - st.lastMove > STUCK_TIMEOUT && st.sb && !st.sb.updating) {
      // Data keeps coming but the picture is stuck: jump to the newest frame instead of reconnecting.
      const r = st.sb.buffered;
      if (r.length) jump(Math.max(r.start(r.length - 1), r.end(r.length - 1) - 0.3), 'stuck');
      st.lastMove = now;
    }
    if (st.mode === 'mse') chase();

    if (dbg) {
      const q = video.getVideoPlaybackQuality ? video.getVideoPlaybackQuality() : null;
      const frames = q ? q.totalVideoFrames : 0;
      let lag = 0;
      let ranges = 0;
      try {
        const r = st.sb && st.sb.buffered;
        if (r && r.length) lag = r.end(r.length - 1) - video.currentTime;
        ranges = r ? r.length : 0;
      } catch (e) { /* source buffer gone */ }
      dbg.textContent =
        `${st.mode}${st.rtcFail ? ' (webrtc: ' + st.rtcFail + ')' : ''} · ${frames - lastFrames} fps · lag ${lag.toFixed(2)} s · x${video.playbackRate.toFixed(1)} · jumps ${st.jumps}` +
        (st.jumps ? ' (' + Object.entries(st.why).map(([k, v]) => k + ' ' + v).join(', ') + ')' : '') + ' · ' +
        `reconnects ${st.reconnects} · fragments ${st.fragments} · ranges ${ranges} · ready ${video.readyState}`;
      lastFrames = frames;
    }
  }, 1000);

  connect();
  note('Connecting to the camera…');
  return { video, state: st };
}

(async () => {
  if (!cam) return;
  if (getComputedStyle(cam).position === 'static') cam.style.position = 'relative'; // live.html pins it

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
  const mode = new URLSearchParams(location.search).get('mode') || 'auto';
  window.SS_CAMERA = startPlayer(url.toString(), mode);
})();
