import './api.js';

(async () => {
  const cam = document.getElementById('cam');

  try {
    const printer = await window.SS.api('/api/printer');
    const base = printer && printer.camera_base;
    const stream = printer && printer.camera_stream;

    if (!base || !stream) {
      cam.textContent = 'Camera not configured - set it in Settings.';
      return;
    }

    const { VideoStream } = await import(base + '/video-stream.js');

    class SpoolCamera extends VideoStream {
      constructor() {
        super();
        this.mode = 'mse';
        this.background = true;
      }

      onconnect() {
        const r = super.onconnect();
        if (this.video) this.video.controls = false;
        return r;
      }
    }

    if (!customElements.get('spool-camera')) {
      customElements.define('spool-camera', SpoolCamera);
    }

    const el = document.createElement('spool-camera');
    const wsUrl = new URL(base + '/api/ws?src=' + encodeURIComponent(stream), location.href);
    if (wsUrl.protocol === 'http:') wsUrl.protocol = 'ws:';
    else if (wsUrl.protocol === 'https:') wsUrl.protocol = 'wss:';
    el.src = wsUrl.toString();
    cam.append(el);

    let lastTime = null;
    let lastChange = Date.now();

    setInterval(() => {
      const video = el.video;
      if (!video) return;

      if (video.currentTime !== lastTime) {
        lastTime = video.currentTime;
        lastChange = Date.now();
      }

      if (Date.now() - lastChange > 6000) {
        el.ondisconnect();
        el.onconnect();
        lastChange = Date.now();
      }

      const buffered = video.buffered;
      if (buffered.length > 0) {
        const end = buffered.end(buffered.length - 1);
        if (end - video.currentTime > 3) {
          video.currentTime = end - 0.5;
        }
      }
    }, 2000);
  } catch (e) {
    cam.textContent = 'Camera not configured - set it in Settings.';
  }
})();
