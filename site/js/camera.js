// Camera player (shown in an iframe on the dashboard).
// Built on go2rtc's VideoRTC player loaded from go2rtc itself (<base>/video-rtc.js). Not its demo
// <video-stream> element: that file exports nothing (so `import {VideoStream}` was undefined and the
// camera never started), and it draws the "MSE" label and grey spinner. VideoRTC keeps itself near
// live by itself (playback rate), so this only hides the browser controls and adds a watchdog that
// reconnects a stream that froze - after it started, or if it never starts within 45 s. The K2's
// WebRTC handshake can take 10+ s, so a short start-up timeout would reconnect forever.
import './api.js';

const cam = document.getElementById('cam');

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

(async () => {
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

  let VideoRTC;
  try {
    ({ VideoRTC } = await import(base + '/video-rtc.js'));
  } catch (e) {
    note("Camera: couldn't load the player from go2rtc (" + base + ')');
    return;
  }

  class SpoolCamera extends VideoRTC {
    constructor() {
      super();
      this.mode = 'mse';          // works through the login proxy; WebRTC would need extra ports
      this.background = true;     // keep playing when the tab/iframe isn't visible
      this.visibilityCheck = false;
    }

    oninit() {
      super.oninit();
      this.video.controls = false;
      this.video.muted = true;
      this.video.style.objectFit = 'contain';
      this.video.style.background = '#000';
    }
  }

  if (!customElements.get('spool-camera')) customElements.define('spool-camera', SpoolCamera);

  const el = document.createElement('spool-camera');
  el.style.display = 'block';
  el.style.width = '100%';
  el.style.height = '100%';
  const url = new URL(base + '/api/ws?src=' + encodeURIComponent(stream), location.href);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  el.src = url.toString(); // connects once the element is in the page
  cam.append(el);
  note('Connecting to the camera…');

  let started = false;
  let lastTime = -1;
  let lastMove = Date.now();

  setInterval(() => {
    const v = el.video;
    if (!v) return;
    if (v.controls) v.controls = false;
    if (v.currentTime !== lastTime) {
      lastTime = v.currentTime;
      lastMove = Date.now();
      if (v.currentTime > 0 && !started) {
        started = true;
        note('');
      }
    }
    const limit = started ? 10000 : 45000;
    if (Date.now() - lastMove > limit) {
      note(started ? 'Camera froze - reconnecting…' : 'Still connecting to the camera…');
      started = false;
      lastMove = Date.now();
      el.ondisconnect();
      el.onconnect();
    } else if (started && v.paused) {
      v.play().catch(() => {});
    }
  }, 2000);
})();
