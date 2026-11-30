// Plays a fake go2rtc MSE stream through site/camera.html in headless Chromium and reports how smooth it is.
// Usage: node tools/camera_check.js <fragmented.mp4> [--drop-every N --drop-len M] [--seconds S]
//        [--player-js FILE] [--rtc-js FILE]
// The mp4 must be fragmented one frame per fragment (tests/test_camera_player.py makes one with ffmpeg).
// Fragments are sent in real time (30 fps). --drop-every N --drop-len M leave out the M frames before every N-th
// frame (use N = the clip's keyframe interval), like the K2's feed losing frames: holes in the buffered video.
// Prints JSON: {fps, reconnects, jumps, frames}. --player-js / --rtc-js serve other files as js/camera.js and
// <base>/video-rtc.js (to compare with an older player).
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const args = process.argv.slice(2);
const opt = (name, def) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : def;
};
const mp4 = fs.readFileSync(args[0]);
const dropEvery = Number(opt('--drop-every', 0));
const dropLen = Number(opt('--drop-len', 0));
const seconds = Number(opt('--seconds', 12));
const playerJs = opt('--player-js', null);
const rtcJs = opt('--rtc-js', null);
const SITE = path.resolve(__dirname, '..', 'site');

// Split into the init segment (ftyp+moov) and one buffer per moof+mdat.
function split(buf) {
  const boxes = [];
  for (let at = 0; at < buf.length;) {
    const size = buf.readUInt32BE(at);
    boxes.push({ type: buf.toString('latin1', at + 4, at + 8), data: buf.subarray(at, at + size) });
    at += size;
  }
  const init = Buffer.concat(boxes.filter((b) => b.type === 'ftyp' || b.type === 'moov').map((b) => b.data));
  const frags = [];
  for (let i = 0; i < boxes.length; i++) {
    if (boxes[i].type === 'moof') frags.push(Buffer.concat([boxes[i].data, boxes[i + 1].data]));
  }
  return { init, frags };
}

(async () => {
  const { init, frags } = split(mp4);
  const browser = await chromium.launch();
  const page = await browser.newPage();
  if (args.includes('--verbose')) page.on('console', (m) => console.error('page:', m.text()));
  setTimeout(() => { console.error('camera_check: timed out'); process.exit(2); }, (seconds + 30) * 1000).unref();
  const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml' };

  await page.route('http://spool.test/**', async (route) => {
    const p = new URL(route.request().url()).pathname;
    if (p === '/api/printer') {
      return route.fulfill({ json: { camera_base: '/rtc', camera_stream: 'k2', camera_url: '' } });
    }
    let file = path.join(SITE, p);
    if (p === '/js/camera.js' && playerJs) file = playerJs;
    if (p === '/rtc/video-rtc.js' && rtcJs) file = rtcJs;
    if (!fs.existsSync(file) || fs.statSync(file).isDirectory()) return route.fulfill({ status: 404, body: '' });
    return route.fulfill({ body: fs.readFileSync(file), contentType: types[path.extname(file)] || 'application/octet-stream' });
  });

  let connections = 0;
  await page.routeWebSocket(/\/rtc\/api\/ws/, (ws) => {
    connections += 1;
    let timer = null;
    ws.onMessage((msg) => {
      let m;
      try { m = JSON.parse(msg); } catch (e) { return; }
      if (m.type !== 'mse') return;
      ws.send(JSON.stringify({ type: 'mse', value: 'video/mp4; codecs="avc1.640029"' }));
      ws.send(init);
      // go2rtc starts each viewer at a keyframe; the test clip has one every 60 frames (frame 0 is one).
      const t0 = Date.now();
      let i = 0;
      timer = setInterval(() => {
        const due = Math.floor((Date.now() - t0) / (1000 / 30));
        for (; i <= due && i < frags.length; i++) {
          if (dropEvery && i > 0 && (i + dropLen) % dropEvery < dropLen) continue;
          ws.send(frags[i]);
        }
      }, 10);
    });
    ws.onClose(() => clearInterval(timer));
  });

  await page.goto('http://spool.test/camera.html' + (args.includes('--verbose') ? '?debug' : ''));
  await page.waitForTimeout(3000);
  const frames = async () => page.evaluate(() => {
    const v = document.querySelector('video') ||
      (document.querySelector('spool-camera') && document.querySelector('spool-camera').video);
    return v && v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality().totalVideoFrames : 0;
  });
  const f0 = await frames();
  await page.waitForTimeout(seconds * 1000);
  const f1 = await frames();
  const st = await page.evaluate(() => (window.SS_CAMERA ? { jumps: window.SS_CAMERA.state.jumps } : {}));
  console.log(JSON.stringify({ fps: +((f1 - f0) / seconds).toFixed(1), reconnects: connections - 1, frames: f1, ...st }));
  await browser.close();
  process.exit(0);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
