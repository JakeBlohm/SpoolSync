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

## Storage and moisture

The Storage page organises spools into named groups and standalone slots. A group is created with a name and a slot count from 1 to 32; its slots are named `1` through `N` in position order. A spool is assigned to one storage slot, or left unplaced. Each slot can have its own protection; otherwise it inherits the group protection, and if the group has none the effective protection is `exposed`. Groups and slots can be renamed, have their protection changed, have slots added, or be deleted only when they do not hold a spool.

On the Spools page:

- **Move** sends a spool to a chosen storage slot, or unplaces it when no slot is chosen. If the target slot already holds another spool, the two spools swap: the other spool goes to the moved spool's previous storage slot, or becomes unplaced if the moved spool had no previous storage slot.
- **Load** puts the spool in printer slot 0. If another spool is already loaded, it is unloaded first to its home slot if that slot is free, otherwise it becomes unplaced. Loading also records the spool's current storage slot as its home slot when it has one.
- **Unload** removes the spool from printer slot 0 and returns it to a chosen slot, its home slot if that slot is free, or unplaced.

Moisture is an estimate, not a measurement. For each spool, SpoolSync starts from the stored moisture value and the `moisture_updated_at` timestamp, or the spool creation time if no moisture timestamp exists, then advances the estimate to the current time. The rate comes from the preset's `moisture_rate` when set, otherwise from the material table, for example PLA `1/30` per day, PETG `1/14` per day, and TPU `1/5` per day, otherwise the default `1/14` per day. The rate is multiplied by the effective protection: `exposed` 1.0, `container` 0.25, and `sealed` 0.1. The estimate is clamped between 0 and 1.5. The status is `dry` below 0.5, `ok` below 1.0, and `needs drying` at 1.0 or above. When the protection is `drying`, the estimate decreases by 0.25 per hour instead of increasing.

The Dried button uses `mark_dried`, which sets the spool's moisture to 0 and sets both `dried_at` and `moisture_updated_at` to the current time, restarting the moisture estimate from zero.

## Printer control

The dashboard Control card shows the printer state and the current hotend and bed temperatures, along with their target values. It uses the control status returned by the active printer adapter.

- Temperature presets: PLA sets the hotend to 210 °C and the bed to 60 °C. PETG sets the hotend to 240 °C and the bed to 80 °C. Off sets both targets to 0 °C.
- Home: Home All sends `G28` to home all axes. The control API also supports `XY` (`G28 X Y`) and `Z` (`G28 Z`).
- Jog: move X, Y, or Z by 0.1, 1, 10, or 50 mm; Z is limited to 0.1, 1, or 10 mm. The axis must already be homed.
- Motors off: runs the configured macro named `Motors off`, which disables the stepper motors.
- Light: toggles the printer light with `SET_PIN PIN=LED VALUE=1` or `SET_PIN PIN=LED VALUE=0`.
- Backend: `printer.adapter` in `config.yaml` selects the printer backend: `moonraker`, `creality_ws`, or `fake`.

## Install the web app on your phone

1. Open the SpoolSync site in Chrome or Safari on your phone.
2. Use the browser menu to choose **Add to Home Screen** (in Safari, use Share, then **Add to Home Screen**).
3. Behind a login proxy, the web app manifest uses `crossorigin=use-credentials`, so the service worker and manifest fetches carry the auth cookie.


## Updating

Settings → **Updates** shows the version that's running. **Check for updates** lists new work on GitHub,
**Update now** pulls it, installs requirements and restarts SpoolSync (a few seconds), and **Roll back**
returns to the version from before the last update. It only fast-forwards, and refuses while printing or if
files in the install were edited by hand. The first time, update the old way once:
`cd /opt/spoolsync && git pull --ff-only && systemctl restart spoolsync`.

## Where spools live and what feeds the printer

On the Storage page, make groups (with numbered slots, or "No slots" for a shelf) and standalone slots.
Tick **Print from here** on anything that feeds the printer, and set which materials may print from it, and
which materials *must* print from it (e.g. the TPU holder: TPU only, required for TPU). **Load** then:
keeps a spool where it is if it may print from there (PLA in the S4), otherwise moves it to the right place,
asking which slot if there's a choice and where the spool it replaces should go. Only one spool feeds at a time
without a CFS. With the K2's Creality link (on automatically with the moonraker adapter), Load also sets the
printer's external filament type, colour and temperatures - no touching the printer screen.

## Loading on the printer

With the K2's Creality link on, **Load** in SpoolSync sets the printer's filament and shows *Ready to load*;
press Load on the printer and feed the filament - SpoolSync sees the printer finish and marks the spool as
loaded. Unloading on the printer is noticed too. If you load or pick a filament on the printer's screen without
SpoolSync, it picks the matching stored spool (same material, closest colour) - automatically when there's
exactly one, with an Undo - or asks which one on the dashboard.

## Heater safety

Heaters switched on from the Control card turn themselves off after 30 minutes if no print starts
(`control.heater_timeout_min`).

## Files
The Files tab is the printer's own gcode storage: browse folders, upload (button or drag files onto
the page), drag files onto folders to move them, rename, download, delete, and start a print.
