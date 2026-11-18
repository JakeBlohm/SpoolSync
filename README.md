# SpoolSync

SpoolSync tracks filament spool levels on a Creality K2 using the HelixScreen box, Moonraker, and RFID tags, then serves a LAN web dashboard for inventory, prints, presets, and settings.

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./serve.sh
```

## Proxmox LXC install

On Debian 12:

```bash
apt install python3-venv git
git clone <repo-url> spoolsync
cd spoolsync
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Edit `config.yaml`:

```yaml
demo: false
printer:
  adapter: moonraker
  host: <printer-ip>
```

Create a systemd unit, for example `/etc/systemd/system/spoolsync.service`:

```ini
[Unit]
Description=SpoolSync
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=/path/to/spoolsync
Environment=SPOOLSYNC_HOST=0.0.0.0
ExecStart=/path/to/spoolsync/serve.sh
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Then:

```bash
systemctl daemon-reload
systemctl enable --now spoolsync
```

## Docker

```bash
docker build -t spoolsync .
docker run -p 8000:8000 -v $(pwd)/data:/app/data spoolsync
```

## Phase 0 probe

Run the probe from a machine that can reach the printer:

```bash
python3 tools/probe_k2.py <ip>
```

Send the generated `probe_output/` directory back to the developer.

## Orca check script setup

In Orca Slicer post-processing, add:

```text
python3 /path/spoolsync-check.py --server http://<lxc-ip>:8000;
```

Orca appends the G-code path. Add `--warn-only` to make short filament warnings non-fatal.

## Android app

Build the Android SDK once:

```bash
tools/setup_android_sdk.sh
```

Then build the debug APK:

```bash
. tools/android_env.sh
cd android
./gradlew assembleDebug
```

The APK is written to:

```text
android/app/build/outputs/apk/debug/app-debug.apk
```

Install it on a Pixel:

1. Enable Developer options and USB debugging on the phone.
2. Run `adb install -r app-debug.apk` from the build machine, or copy the APK to the phone and open it, allowing 'Install unknown apps'.
3. On first run, open the SpoolSync Settings page on a PC, scan the 'Connect the app' QR code with the Pixel camera, and let the app save the server URL and token.
4. Keep NFC on.
5. To write a tag, open Inventory, choose a spool, tap Write tag, and hold a blank MIFARE Classic 1K tag to the phone.

Warning: writing block 7 changes the sector key to the derived key. The app can rewrite the tag later, but other tools need that key to access the tag.

## Testing the Orca proxy

Enable the proxy in `config.yaml`:

```yaml
orca_proxy:
  enabled: true
printer:
  host: <printer-ip>
```

Restart SpoolSync. In OrcaSlicer printer settings -> Connection, set host type to `Octo/Klipper`, hostname `<lxc-ip>:8000`, and click Test.

Check that:

- The Device tab shows the SpoolSync dashboard.
- Upload & Print sends the G-code file to the K2.
- Moonraker `/websocket` is not proxied yet.

## Camera via go2rtc

Use a go2rtc URL such as:

```text
webrtc:http://<K2>:8000/call/webrtc_local#format=creality
```

## Swap points

| Guess | Default | Where |
| --- | --- | --- |
| Moonraker port | 7125 then 4408 | config.py MOONRAKER_PORTS, printer.port |
| Moonraker reachable | yes | PrinterAdapter: MoonrakerAdapter / CrealityWsAdapter stub |
| box field names/shape | HelixScreen K2 docs, stock + flat | box.parse_box |
| box shows the tag serial | yes, chars 29-34 of `vender[i]` | slot_matcher.match_slot (fallback built in) |
| tag payload key | D_KEY | tagcodec.PAYLOAD_KEY |
| tag date code format | month hex + day + yy | tagcodec.date_code |
| G-code usage lines | `; filament used [g] =` / `; total filament weight [g] :` | gcode.parse_gcode_usage |
| filament i -> CFS slot | slot i+1 (or loaded slot if 1 filament) | usage.filament_to_slot |
| Camera URL | config camera.go2rtc_url | config |
