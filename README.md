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

## Orca Device tab (proxy)

Set in `config.yaml`:

```yaml
orca_proxy:
  enabled: true
printer:
  host: <printer-ip>
```

Restart SpoolSync. In OrcaSlicer printer settings -> Connection, set host type to `Octo/Klipper`, hostname `<lxc-ip>:8000`, and click Test. The Device tab then shows SpoolSync, and uploads/prints go to the K2. Moonraker `/websocket` is not proxied yet.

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
