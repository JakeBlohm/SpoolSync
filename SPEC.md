# SpoolSync - spec

Design spec, section by section (v1-v4 written for the overnight coder, sections 17+ in chat; later
sections beat earlier ones where they differ). SpoolSync tracks grams left on every spool used by a stock
Creality K2 + CFS. It reads the printer read-only over the LAN, deducts each print's usage per
slot, and shows it in a LAN web UI. Section numbers ("SPEC 5.3") are referenced by milestones.

## 0. Golden rules (read these every task)

1. **Never touch the network.** No code path in tests or in the default config may connect to a
   printer, phone or the internet. The default printer adapter is `fake`. Tests use fixtures,
   `httpx.MockTransport`, or injected fake functions. `tests/conftest.py` blocks sockets.
2. **Swap points (SPEC 11) stay behind their seam.** Ports `7125`/`4408` appear only in
   `spoolsync/config.py`, `spoolsync/printer/moonraker.py` and `tools/probe_k2.py`. Moonraker
   `box` field names (`vender`, `remain_len`, `material_type`, `color_value`) appear only in
   `spoolsync/box.py`. AES keys appear only in `spoolsync/tagcodec.py`. check.sh greps for this.
3. Every `.py` file in `spoolsync/` starts with `from __future__ import annotations`.
   Python 3.10+ compatible. Plain functions and small classes, no metaclasses, no ORMs.
4. `spools.remaining_g` changes ONLY inside `inventory.apply_usage()` (one transaction that also
   inserts the `usage` row). Nothing else writes `remaining_g` after creation.
5. Every fixture file under `tests/fixtures/` (except `*.bin` and `tests/fixtures/real/`) contains
   the text `INVENTED FIXTURE - replace with real data` (JSON: a top-level `"_comment"` key).
6. Web pages: every page has `<link rel="icon" href="data:,">` (else /favicon.ico 404s and the
   browser check fails). Only add a `<script src>` for a JS file that exists. No CDNs. Never call
   `console.error` - show errors in the page's `.error-banner` instead. Build DOM with
   `textContent`, never `innerHTML` with data from the API.
7. FastAPI: declare `/api/spools/by-tag/{serial}` BEFORE `/api/spools/{spool_id}`. Mount the static
   site LAST (`app.mount("/", StaticFiles(..., html=True))`) so it doesn't shadow `/api` or `/ws`.
8. Tests run automatically after your edits. A new file = SEARCH/REPLACE with an empty SEARCH.
9. Do NOT write PLAN.md or REPORT.md, and never `git push` - the manager handles those.

## 1. Scope

**Tonight (v1):** Phase 0 probe script; server core (schema, presets, spools, G-code parser,
`box` parser, slot matcher, usage engine, printer adapters, watcher); tag codec (payload +
encryption, server side only); REST API + WebSocket; web UI (Dashboard, Spools, Presets, History,
Settings, camera iframe); Orca post-processing check script; README + Dockerfile.

**v2 (second night, from the user's FEEDBACK.md - SPEC 14):** % = remaining / preset net weight;
preset `cfs_verified` flag + editable CFS codes; sector-1 trailer (block 7) in the tag payload;
Orca Device-tab passthrough proxy; Settings QR code; Android app in `/android`.

**Still not built:** Moonraker WebSocket subscribe, Orca preset export, MQTT/Home Assistant, Spoolman import.

## 2. Stack and file layout

Python 3 + FastAPI + uvicorn + SQLite (stdlib `sqlite3`) + PyYAML + pycryptodome + httpx; pytest.
Front end: plain HTML + CSS + vanilla JS in `site/`, served by FastAPI. No build step, no framework.

```
requirements.txt          fastapi>=0.110 / uvicorn[standard]>=0.29 / pyyaml>=6 / pycryptodome>=3.20 / httpx>=0.27 / pytest>=8
serve.sh                  starts the app on 127.0.0.1:8000 (SPEC 9)
config.yaml               default config (SPEC 3)
Dockerfile, README.md     SPEC 9
spoolsync/__init__.py     __version__ = "0.1.0"
spoolsync/app.py          create_app(config_path=None) -> FastAPI ; app = create_app()
spoolsync/config.py       DEFAULTS, load_config(path), save_config(path, cfg), deep_merge(a, b)
spoolsync/db.py           connect(path), migrate(conn), MIGRATIONS
spoolsync/presets_seed.py PRESETS (list of dicts), seed_presets(conn)
spoolsync/inventory.py    spool + preset functions (SPEC 5.1)
spoolsync/gcode.py        parse_gcode_usage(text) (SPEC 5.2)
spoolsync/tagcodec.py     CFS tag payload + AES (SPEC 5.3)
spoolsync/box.py          SlotReading, parse_box(box), slot_label(n) (SPEC 5.4)
spoolsync/slot_matcher.py match_slot(conn, reading) (SPEC 5.5)
spoolsync/events.py       EventBus (SPEC 5.6)
spoolsync/usage.py        filament_to_slot(), UsageEngine (SPEC 5.7)
spoolsync/printer/__init__.py   empty
spoolsync/printer/adapter.py    PrinterSnapshot, PrinterAdapter, make_adapter(cfg) (SPEC 5.8)
spoolsync/printer/fake.py       FakeAdapter
spoolsync/printer/moonraker.py  MoonrakerAdapter
spoolsync/printer/creality_ws.py CrealityWsAdapter (stub)
spoolsync/watcher.py      Watcher (SPEC 5.9)
spoolsync/demo.py         seed_demo(conn, bus) (SPEC 5.10)
spoolsync/demo_data/box_demo.json   demo box data (SPEC 5.10; folder name must NOT be "demo" - it would clash with demo.py)
spoolsync/api.py          APIRouter with every /api route (SPEC 6)
site/index.html spools.html presets.html history.html settings.html
site/css/style.css  site/js/api.js  site/js/dashboard.js  spools.js  presets.js  history.js  settings.js
tools/probe_k2.py         Phase 0 probe (SPEC 8.1)
orca/spoolsync-check.py   Orca post-processing script (SPEC 8.2)
tests/conftest.py  tests/test_*.py  tests/fixtures/...
```

## 3. Config (`config.yaml`, `spoolsync/config.py`)

`DEFAULTS` in config.py (and the same content in config.yaml):

```yaml
demo: true                 # seed demo spools + prints when the database has no spools
database:
  path: data/spoolsync.db
printer:
  adapter: fake            # fake | moonraker | creality_ws
  host: ""
  port: 0                  # 0 = auto-probe MOONRAKER_PORTS on first connect
  poll_seconds: 5
camera:
  go2rtc_url: ""           # e.g. http://192.168.1.20:1984/stream.html?src=k2 ; "" = not configured
spools:
  low_threshold_g: 100
  archive_at_g: 5
api:
  token: ""                # "" = no auth. Else /api/* needs header "Authorization: Bearer <token>"
orca_proxy:
  enabled: false
```

Also in config.py: `MOONRAKER_PORTS = [7125, 4408]`.
`load_config(path)`: missing file -> deep copy of DEFAULTS; else `deep_merge(DEFAULTS, yaml)`.
`deep_merge(a, b)` returns a new dict: nested dicts merged, other values from b win.
`save_config(path, cfg)` writes YAML (`yaml.safe_dump(cfg, sort_keys=False)`).
Config path: `create_app(config_path)` arg, else env `SPOOLSYNC_CONFIG`, else `config.yaml`.

## 4. Database (`spoolsync/db.py`)

`connect(path)`: create parent dir, `sqlite3.connect(path, check_same_thread=False, timeout=10)`,
`row_factory = sqlite3.Row`, `PRAGMA foreign_keys=ON`, then `migrate(conn)`; return conn.
`migrate(conn)`: table `schema_version(version INTEGER)`; run every `MIGRATIONS[i]` script with
index >= current version via `executescript`, then store `len(MIGRATIONS)`. To add columns later,
APPEND a new script to MIGRATIONS - never edit an old one.

### 4.1 Migration 1 (exact)

```sql
CREATE TABLE presets (id INTEGER PRIMARY KEY AUTOINCREMENT, brand TEXT NOT NULL, material TEXT NOT NULL,
  name TEXT NOT NULL, colour_hex TEXT NOT NULL DEFAULT '#FFFFFF', density_g_cm3 REAL NOT NULL,
  diameter_mm REAL NOT NULL DEFAULT 1.75, net_weight_g REAL NOT NULL DEFAULT 1000, spool_weight_g REAL NOT NULL,
  nozzle_temp INTEGER, bed_temp INTEGER, cfs_material_code TEXT NOT NULL, cfs_vendor_code TEXT NOT NULL);
CREATE TABLE spools (id INTEGER PRIMARY KEY AUTOINCREMENT, preset_id INTEGER NOT NULL REFERENCES presets(id),
  colour_hex TEXT NOT NULL, colour_name TEXT NOT NULL DEFAULT '', tag_uid TEXT, remaining_g REAL NOT NULL,
  initial_g REAL NOT NULL, low_threshold_g REAL NOT NULL DEFAULT 100, opened_at TEXT, location TEXT NOT NULL DEFAULT '',
  archived INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE printers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, host TEXT NOT NULL DEFAULT '',
  moonraker_port INTEGER NOT NULL DEFAULT 0, go2rtc_stream TEXT NOT NULL DEFAULT '');
CREATE TABLE slots (printer_id INTEGER NOT NULL, slot_no INTEGER NOT NULL, spool_id INTEGER REFERENCES spools(id),
  tag_seen TEXT NOT NULL DEFAULT '', present INTEGER NOT NULL DEFAULT 0, material_code TEXT NOT NULL DEFAULT '',
  colour_hex TEXT NOT NULL DEFAULT '', updated_at TEXT, PRIMARY KEY (printer_id, slot_no));
CREATE TABLE prints (id INTEGER PRIMARY KEY AUTOINCREMENT, printer_id INTEGER NOT NULL DEFAULT 1, filename TEXT NOT NULL,
  started_at TEXT NOT NULL, ended_at TEXT, state TEXT NOT NULL, progress REAL NOT NULL DEFAULT 0,
  estimated INTEGER NOT NULL DEFAULT 0, usage_known INTEGER NOT NULL DEFAULT 1);
CREATE TABLE usage (id INTEGER PRIMARY KEY AUTOINCREMENT, print_id INTEGER REFERENCES prints(id),
  spool_id INTEGER NOT NULL REFERENCES spools(id), slot_no INTEGER, grams REAL NOT NULL,
  source TEXT NOT NULL CHECK (source IN ('gcode','partial','manual')), created_at TEXT NOT NULL);
INSERT INTO printers (id, name) VALUES (1, 'K2');
INSERT INTO slots (printer_id, slot_no) VALUES (1, 0);
INSERT INTO sqlite_sequence (name, seq) VALUES ('spools', 99);
```

### 4.1b Migration 2 (v2, APPEND to MIGRATIONS - never edit migration 1)

```sql
ALTER TABLE presets ADD COLUMN cfs_verified INTEGER NOT NULL DEFAULT 0;
UPDATE presets SET cfs_verified = 1 WHERE cfs_material_code IN ('101001', '106002');
```

Spool ids start at 100 so the tag serial (`000100`) never collides with stock Creality tags
(serial `000001`). Slot numbers: 1-16 = CFS (unit 1 slots A-D = 1-4, unit 2 = 5-8 ...), 0 = side holder.
Times are ISO strings: `datetime.now().isoformat(timespec="seconds")`.

### 4.2 Presets seed (`spoolsync/presets_seed.py`)

`PRESETS` = these 16 rows in this order (ids are insertion order). `seed_presets(conn)` inserts
them only when `presets` is empty. `tests/test_presets.py` parses the `- preset |` lines below
from SPEC.md and asserts PRESETS matches them exactly. Only CFS material codes 101001 (Creality Hyper PLA)
and 106002 (Creality Hyper PETG) are verified; every other code (100001 included) is a GUESS.
`presets_seed.VERIFIED_CFS_CODES = ("101001", "106002")`; `seed_presets` sets `cfs_verified = 1` for
rows whose code is in it, else 0 (the `- preset |` lines below stay unchanged - verified is NOT a column
in them). vendor 0276 = Creality, 0000 = generic.

Columns: id | brand | material | name | colour_hex | density_g_cm3 | net_weight_g | spool_weight_g | nozzle_temp | bed_temp | cfs_material_code | cfs_vendor_code (diameter_mm is 1.75 for all)

- preset | 1 | Sunlu | PLA | Sunlu PLA | #FFFFFF | 1.24 | 1000 | 155 | 210 | 60 | 100001 | 0000
- preset | 2 | Sunlu | PLA+ | Sunlu PLA+ | #FFFFFF | 1.24 | 1000 | 155 | 215 | 60 | 100001 | 0000
- preset | 3 | Sunlu | PETG | Sunlu PETG | #000000 | 1.27 | 1000 | 155 | 240 | 75 | 100003 | 0000
- preset | 4 | Sunlu | Silk PLA | Sunlu Silk PLA | #C0C0C0 | 1.24 | 1000 | 155 | 215 | 60 | 100001 | 0000
- preset | 5 | Sunlu | TPU | Sunlu TPU 95A | #FFFFFF | 1.21 | 1000 | 155 | 225 | 50 | 100008 | 0000
- preset | 6 | Creality | PLA | Creality Hyper PLA | #FFFFFF | 1.24 | 1000 | 140 | 220 | 60 | 101001 | 0276
- preset | 7 | Creality | PETG | Creality Hyper PETG | #000000 | 1.27 | 1000 | 140 | 250 | 75 | 106002 | 0276
- preset | 8 | Creality | PLA | Creality CR-PLA | #FFFFFF | 1.24 | 1000 | 140 | 210 | 60 | 100001 | 0276
- preset | 9 | Creality | PLA+ | Creality EN-PLA+ | #FFFFFF | 1.24 | 1000 | 140 | 215 | 60 | 100001 | 0276
- preset | 10 | eSUN | PLA+ | eSUN PLA+ | #FFFFFF | 1.24 | 1000 | 224 | 215 | 60 | 100001 | 0000
- preset | 11 | eSUN | PETG | eSUN PETG | #000000 | 1.27 | 1000 | 224 | 240 | 75 | 100003 | 0000
- preset | 12 | Generic | PLA | Generic PLA | #FFFFFF | 1.24 | 1000 | 200 | 210 | 60 | 100001 | 0000
- preset | 13 | Generic | PETG | Generic PETG | #FFFFFF | 1.27 | 1000 | 200 | 240 | 75 | 100003 | 0000
- preset | 14 | Generic | ABS | Generic ABS | #FFFFFF | 1.04 | 1000 | 200 | 250 | 100 | 100004 | 0000
- preset | 15 | Generic | ASA | Generic ASA | #FFFFFF | 1.07 | 1000 | 200 | 255 | 100 | 100005 | 0000
- preset | 16 | Generic | TPU | Generic TPU | #FFFFFF | 1.21 | 1000 | 200 | 225 | 50 | 100008 | 0000

## 5. Core modules

### 5.1 `spoolsync/inventory.py` (all functions take `conn` first; return plain dicts)

Spool dict shape (used everywhere, API included):
`{id, preset_id, preset_name, brand, material, colour_hex, colour_name, label, remaining_g, initial_g,
full_g, percent, low, low_threshold_g, tag_uid, serial, location, notes, archived, opened_at, created_at}`
where `label = f"{preset_name} {colour_name}".strip()`, `full_g` = the preset's `net_weight_g` (a full spool; add `p.net_weight_g AS full_g`
to `_SPOOL_SELECT`), `percent = min(100, round(100*remaining_g/full_g))` (0 if full_g is 0)
- **v2: NOT / initial_g**, `low = remaining_g <= low_threshold_g`, `serial = f"{id:06d}"`,
`archived` is a bool, grams rounded to 1 decimal.

- `list_presets(conn) -> list[dict]`, `get_preset(conn, preset_id) -> dict | None`
- `create_preset(conn, data: dict) -> dict` (keys = presets columns except id; diameter_mm default 1.75,
  cfs_verified default 0). Preset dicts include `cfs_verified` as a bool.
- `update_preset_codes(conn, preset_id, fields: dict) -> dict` (v2) allowed keys: `cfs_material_code`
  (exactly 6 chars, digits/uppercase letters, else `ValueError("cfs_material_code")`), `cfs_vendor_code`
  (exactly 4 such chars, else `ValueError("cfs_vendor_code")`), `cfs_verified` (bool -> 0/1). Other keys ->
  `ValueError`. Unknown preset -> `ValueError("unknown preset")`. Returns the preset dict.
- `get_spool_by_uid(conn, uid) -> dict | None` (v2): non-archived spool whose `upper(tag_uid)` == uid.upper().
- `create_spool(conn, preset_id, colour_hex=None, colour_name="", remaining_g=None, location="", notes="", low_threshold_g=100, tag_uid=None) -> dict`
  colour_hex defaults to the preset's, remaining_g to preset net_weight_g; initial_g = remaining_g.
  Unknown preset -> `ValueError("unknown preset")`.
- `get_spool(conn, spool_id) -> dict | None`
- `list_spools(conn, material=None, brand=None, low=False, archived=False, q=None) -> list[dict]`
  archived=False hides archived spools, archived=True shows ONLY archived. `q` = case-insensitive
  substring of label. Order by id.
- `update_spool(conn, spool_id, fields: dict) -> dict` allowed keys: preset_id, colour_hex,
  colour_name, location, notes, low_threshold_g, tag_uid. Other keys -> `ValueError`.
- `archive_spool(conn, spool_id) -> dict` sets archived=1 and clears it from `slots`.
- `apply_usage(conn, spool_id, grams, source, print_id=None, slot_no=None, archive_at_g=5.0) -> dict`
  ONE transaction (`with conn:`): insert usage row, `remaining_g = max(0, remaining_g - grams)`,
  archive when the new remaining_g <= archive_at_g. Returns the updated spool dict.
- `weigh_in(conn, spool_id, gross_g) -> dict`: `net = max(0, gross_g - preset.spool_weight_g)`;
  `apply_usage(conn, id, remaining_g - net, "manual")` (negative grams = weight added). Returns spool.
- `spool_usage(conn, spool_id, limit=50) -> list[dict]` rows `{id, print_id, filename, slot_no, grams, source, created_at}` newest first.

### 5.2 `spoolsync/gcode.py`

`parse_gcode_usage(text: str) -> dict` returns `{"grams": list[float] | None, "types": list[str], "colours": list[str]}`.
Regexes, multiline + case-insensitive, first match wins:
1. `^;\s*filament used \[g\]\s*=\s*(.+)$` -> split on `,`, strip, float.
2. else `^;\s*total filament weight \[g\]\s*:\s*(.+)$` -> same.
3. none, or any value not a number -> grams None.
`types`: `^;\s*filament_type\s*=\s*(.+)$` split on `;`. `colours`: `^;\s*filament_colou?r\s*=\s*(.+)$`
split on `;`, uppercased. Missing -> `[]`.

Fixtures in `tests/fixtures/gcode/` (create exactly):
- `orca_single.gcode`: lines `; INVENTED FIXTURE - replace with real data`, `; generated by OrcaSlicer 2.2.0`,
  `G28`, `G1 X10 Y10 E1.0`, `; filament used [mm] = 4123.45`, `; filament used [g] = 12.30`,
  `; filament_type = PETG`, `; filament_colour = #000000` -> grams [12.3]
- `orca_multi.gcode`: same style with `; filament used [g] = 12.34, 0.00, 5.10, 0.00`,
  `; filament_type = PLA;PLA;PETG;PLA`, `; filament_colour = #FFFFFF;#000000;#E53935;#1E88E5`
- `crealityprint_multi.gcode`: marker line, `; HEADER_BLOCK_START`, `; generated by Creality_Print V6.0`,
  `; total filament weight [g] : 20.00,8.00`, `; HEADER_BLOCK_END`, `G28` -> grams [20.0, 8.0]
- `no_usage.gcode`: marker line, `G28`, `G1 X1` -> grams None

### 5.3 `spoolsync/tagcodec.py` (TagCodec - port of MakaiView/cfs-programmer, MIT)

Payload = 48 ASCII chars, fields in order (`FIELDS` list of (name, length)):
`date 5, vendor 4, batch 2, material 6, colour 7, length 4, serial 6, reserved 14`.

```python
U_KEY = bytes([113, 51, 98, 117, 94, 116, 49, 110, 113, 102, 90, 40, 112, 102, 36, 49])  # UID -> sector Key A
D_KEY = bytes([72, 64, 67, 70, 107, 82, 110, 122, 64, 75, 65, 116, 66, 74, 112, 50])     # payload
PAYLOAD_KEY = D_KEY   # GUESS: cfs-programmer docs say d_key; its firmware writes with u_key. Swap here only.
DATA_BLOCKS = (4, 5, 6)   # sector 1
TRAILER_BLOCK = 7         # v2
ACCESS_BITS = bytes.fromhex("FF078069")   # v2: access bytes FF 07 80 + GPB 69 (user-specified)
DEFAULT_KEY = bytes.fromhex("FFFFFFFFFFFF")   # blank-tag key
```
- `sector_trailer(uid: bytes) -> bytes` (v2): `k = derive_key_a(uid)`; return `k + ACCESS_BITS + k`
  (16 bytes: Key A, access bits, Key B = the same derived key).
- `date_code(d: date) -> str`: `f"{d.month:X}{d.day:02d}{d.year % 100:02d}"` (5 chars; GUESS).
- `length_code(grams, density_g_cm3, diameter_mm=1.75) -> str`: metres =
  `grams / (density * pi * (diameter_mm/20)**2) / 100`, int, clamp 0..0xFFFF, `f"{m:04X}"`.
  (1000 g, 1.24, 1.75 -> "014F").
- `build_payload(fields: dict) -> str`: every field required except reserved (default 14 zeros);
  each value must be exactly its length and uppercase alphanumeric, else `ValueError(field name)`.
- `split_fields(text: str) -> dict`: cut by FIELDS as far as the text goes (40-char box records stop
  inside `reserved`).
- `encrypt_payload(plain: str) -> bytes`: `AES.new(PAYLOAD_KEY, AES.MODE_ECB).encrypt(plain.encode("ascii"))`
  (48 bytes = 3 blocks; ECB == CBC-with-zero-IV per block, which is what the firmware does).
- `decrypt_payload(data: bytes) -> str`: inverse.
- `derive_key_a(uid: bytes) -> bytes`: repeat uid to 16 bytes (`(uid * 16)[:16]`), AES-ECB encrypt
  with U_KEY, first 6 bytes.
- `payload_for_spool(spool: dict, preset: dict, today: date) -> str`: date_code(today),
  vendor=preset cfs_vendor_code, batch "A2", material=preset cfs_material_code,
  colour = "0" + spool colour_hex without "#" uppercased, length = length_code(remaining_g, density, diameter),
  serial = f"{spool['id']:06d}".

Tests: round-trip; field validation; length_code value above; split_fields on the 40-char record
`BB5250276A21010010FFFFFF0165000001000000` -> vendor 0276, material 101001, colour 0FFFFFF, serial 000001;
`derive_key_a(bytes.fromhex("60EA1221")).hex().upper() == "1F1E83A97182"` marked
`@pytest.mark.xfail(strict=False, reason="vector from cfs-programmer docs, unverified")`;
`tests/fixtures/real_tag.bin` test: if missing -> `pytest.skip("place a MIFARE 1K dump (1024 bytes) at tests/fixtures/real_tag.bin")`;
else decrypt bytes 64..112 (blocks 4-6) -> 48 chars all `isalnum()`, re-encrypt equals original.

### 5.4 `spoolsync/box.py`

```python
@dataclass
class SlotReading:
    slot_no: int
    present: bool
    material_code: str = ""   # "101001" (stock) or "" (flat schema)
    material_name: str = ""   # "PLA" (flat schema) or ""
    colour_hex: str = ""      # "#RRGGBB" uppercase
    vendor_code: str = ""
    serial: str = ""
    remaining_m: float | None = None
    raw_tag: str = ""         # the 40-char record, "" if none
    def tag_key(self) -> str:  # what slots.tag_seen stores
        return self.raw_tag or f"{self.material_code}|{self.material_name}|{self.colour_hex}|{int(self.present)}"
```
- `slot_label(slot_no) -> str`: 0 -> "Side", else `f"{(n-1)//4+1}{'ABCD'[(n-1)%4]}"` (1 -> "1A", 6 -> "2B").
- `parse_box(box: dict | None) -> dict` returns `{"slots": list[SlotReading], "loaded_slot": int | None}`.
  None/empty -> no slots.
  - **Flat schema** (has key `slots`, a list): per entry: slot_no = 0 if `external` else `index + 1`;
    present = bool(present); material_name = material unless "None"; colour_hex = color upper;
    vendor/serial empty. loaded_slot = `box["loaded_slot"] + 1` if it is an int else None.
  - **Stock schema** (keys `T1`..`T4`): skip a unit that is not a dict, has no `vender` list, or whose
    `state` is "None"/"-1". For i in 0..3: slot_no = (u-1)*4 + i + 1. `vender[i]` lower in ("none","")
    -> present False. "unknown" -> present True, no tag. A 40-char string -> raw_tag, and
    `tagcodec.split_fields` gives vendor_code and serial. material_code = `material_type[i]`,
    colour_hex = "#" + `color_value[i][1:]` upper (value is "0RRGGBB"), remaining_m = float(`remain_len[i]`)
    or None if not a number. loaded_slot None.
Fixtures `tests/fixtures/box_stock.json` and `tests/fixtures/box_flat.json` hold a Moonraker
response `{"_comment": "# INVENTED FIXTURE - replace with real data", "result": {"status": {"box": {...}}}}`.
Stock box: T1 = `state "connect"`, `vender ["BB5250276A21010010FFFFFF0165000001000000","unknown","none","none"]`,
`remain_len ["35","57","52","52"]`, `color_value ["0FFFFFF","0000000","00A2989","0C12E1F"]`,
`material_type ["101001","101001","101001","101001"]`, plus `version "1.1.3"`, `sn "10000882925"`;
T2 = `{"state": "None", "sn": "-1"}`; top level also `state "connect"`, `filament 1`, `auto_refill 0`.
-> 4 readings (slots 1-4; slot 1 serial "000001", slot 3 present False).
Flat box: `api_version 1`, `loaded_slot 1`, slots index 0 PETG #000000 present, 1 PLA #FFFFFF present loaded,
2 material "None" present false, 3 PLA #1E88E5 present, and an `external: true` TPU #FF0000 entry
-> 5 readings, slot_nos [1,2,3,4,0], loaded_slot 2.

### 5.5 `spoolsync/slot_matcher.py`

`match_slot(conn, reading: SlotReading) -> int | None` (spool id):
1. Not present -> None.
2. `serial` all digits and `int(serial) >= 100`: return that spool's id if it exists and is not
   archived; otherwise continue with step 3.
3. Fallback: non-archived spools whose `colour_hex` equals reading.colour_hex (case-insensitive) AND
   (material_code given ? preset `cfs_material_code` == it : preset `material` equals material_name,
   case-insensitive) AND (vendor_code given and not "0000" ? preset `cfs_vendor_code` == it : True).
   Exactly one candidate -> its id; zero or several -> None (the UI asks the user).

### 5.6 `spoolsync/events.py`

`EventBus`: `subscribe(fn)` where `fn(name: str, data: dict)`; `publish(name, data)` calls every
subscriber, catching and printing exceptions (never raises); keeps `self.history` = last 50
`(name, data)` tuples. Event names: `slot_changed`, `print_started`, `print_progress`,
`print_finished`, `spool_low`. (MQTT later = one more subscriber.)

### 5.7 `spoolsync/usage.py`

`filament_to_slot(index: int, count: int, loaded_slot: int | None = None) -> int`: if count == 1 and
loaded_slot -> loaded_slot; else index + 1. (GUESS: filament i prints from CFS slot i+1. Swap here only.)

`class UsageEngine(conn, bus, printer_id=1, archive_at_g=5.0)`; attribute `active: dict | None`.
- `start(filename, gcode_text, slot_spools: dict[int, int | None], progress=0.0, loaded_slot=None) -> int`:
  insert prints row (state "printing", progress). `usage = parse_gcode_usage(gcode_text or "")`.
  grams None -> set `usage_known=0`, plan = {}. Else for each index i with grams > 0:
  `slot = filament_to_slot(i, len(grams), loaded_slot)`;
  `plan[slot] = {"grams": g, "segments": [[slot_spools.get(slot), progress]]}`.
  `active = {"print_id", "filename", "plan", "start_progress": progress, "progress": progress}`.
  Publish `print_started`. Return print id.
- `update_progress(p)`: store in active and in prints.progress.
- `swap(slot_no, new_spool_id, p)`: if slot_no in plan and new id differs from the last segment's,
  append `[new_spool_id, p]`.
- `finish(state, p) -> list[dict]`: end_p = 1.0 if state == "complete" else min(max(p, 0), 1).
  For each slot plan, each segment k: seg_end = next segment start or end_p;
  grams = round(plan_grams * max(0, seg_end - seg_start), 2); skip if grams == 0 or spool id None.
  source = "gcode" if state == "complete" and one segment and start_progress == 0 else "partial".
  `inventory.apply_usage(...)`; if remaining went from > low_threshold_g to <= it publish `spool_low`.
  Update prints row: state, ended_at, progress=end_p, estimated = 1 if (state != "complete" or any slot
  has >1 segment or start_progress > 0) else 0. Publish `print_finished`. Set active None.
  Return the updated spool dicts.
- `status() -> dict | None`: None when idle, else `{"print_id", "filename", "progress", "needed": [{"slot_no",
  "label", "grams"}]}` where grams = round(plan_grams * (1 - progress), 1).

Tests (`tests/test_usage.py`, spool of 1000 g): complete with orca_single (slot 1) -> 987.7 g, source gcode,
estimated 0; cancel at 0.4 with 50 g -> 20 g partial, estimated 1; swap at 0.5 on a 100 g print, complete ->
old spool -50, new spool -50; no_usage -> usage_known 0, no usage rows, grams unchanged.

### 5.8 Printer adapters (`spoolsync/printer/`)

```python
@dataclass
class PrinterSnapshot:
    connected: bool
    state: str              # standby|printing|paused|complete|cancelled|error|offline
    filename: str = ""
    progress: float = 0.0   # virtual_sdcard.progress (file-position ratio, 0..1)
    slots: list = field(default_factory=list)   # list[SlotReading]
    loaded_slot: int | None = None

class PrinterAdapter:
    name = "base"
    def get_snapshot(self) -> PrinterSnapshot: raise NotImplementedError
    def fetch_gcode(self, filename: str) -> str | None: raise NotImplementedError
    def info(self) -> dict: return {"adapter": self.name, "host": "", "port": 0}
```
`make_adapter(cfg) -> PrinterAdapter` by `cfg["printer"]["adapter"]`: fake -> `FakeAdapter.demo()`,
moonraker -> `MoonrakerAdapter(host, port)`, creality_ws -> `CrealityWsAdapter(host)`; unknown -> ValueError.
Import the adapter classes inside the function (avoids circular imports).

- `FakeAdapter(snapshots: list[PrinterSnapshot], gcode: dict | None = None)`: `get_snapshot` returns
  snapshots in order, then repeats the last. `fetch_gcode` -> `gcode.get(filename)`. `name = "fake"`.
  `FakeAdapter.demo()` loads `spoolsync/demo_data/box_demo.json` (`Path(__file__).resolve().parent.parent / "demo_data" / "box_demo.json"`),
  `parse_box(data["result"]["status"]["box"])`, one snapshot `connected=True, state="standby"`.
- `MoonrakerAdapter(host, port=0, client: httpx.Client | None = None, timeout=5.0)`, `name = "moonraker"`.
  Port 0 -> try each `MOONRAKER_PORTS` with `GET /server/info`, keep the first that answers 200.
  `get_snapshot`: `GET /printer/objects/query?box&print_stats&virtual_sdcard`; status = `json["result"]["status"]`;
  state = `print_stats.state`, filename = `print_stats.filename`, progress = `virtual_sdcard.progress`,
  slots/loaded_slot from `parse_box(status.get("box"))`. Any httpx error or bad JSON ->
  `PrinterSnapshot(connected=False, state="offline")`. `fetch_gcode`: `GET /server/files/gcodes/{quote(filename)}`
  twice with headers `Range: bytes=0-65535` and `Range: bytes=-131072`, return head + "\n" + tail
  (a 200 full response is fine too); error -> None. Tests use `httpx.Client(transport=httpx.MockTransport(handler), base_url=...)`.
- `CrealityWsAdapter(host)`: stub; `get_snapshot` returns offline snapshot, `fetch_gcode` None,
  docstring + `# TODO` lines describing the Creality WebSocket fallback (port 9999, used by ha_creality_ws).

### 5.9 `spoolsync/watcher.py`

`class Watcher(adapter, conn, bus, engine, printer_id=1)`; `last_state = None`. `tick() -> PrinterSnapshot`:
1. `snap = adapter.get_snapshot()`. If not connected: return it (change nothing).
2. For each reading: load the slots row; if `reading.tag_key() != row.tag_seen` (or no row):
   `spool_id = match_slot(conn, reading)`; upsert slots row (spool_id, tag_seen, present, material_code,
   colour_hex, updated_at); publish `slot_changed` `{slot_no, label, spool_id}`; if engine.active and the
   slot is in its plan and spool_id is not None -> `engine.swap(slot_no, spool_id, snap.progress)`.
   (Unchanged tag_key -> keep the stored spool_id, so manual assignments survive.)
3. If `snap.state in ("printing", "paused")` and engine.active is None: `text = adapter.fetch_gcode(snap.filename)`;
   `engine.start(snap.filename, text, {slot_no: spool_id for every slots row}, snap.progress, snap.loaded_slot)`.
   (Starting mid-print, e.g. after a server restart, is handled by start_progress.)
4. If engine.active and state in ("printing","paused"): `engine.update_progress(snap.progress)`; publish
   `print_progress` when progress moved >= 0.01 since the last publish.
5. If engine.active and state in ("complete","cancelled","error","standby"): `engine.finish(state if state != "standby" else "cancelled", snap.progress)`.
6. `last_state = snap.state`; `last_snapshot = snap` (also set in step 1 for offline snapshots;
   initialised to None in `__init__`); return snap.

### 5.10 Demo data (`spoolsync/demo.py`, `spoolsync/demo_data/box_demo.json`)

`box_demo.json` (stock schema, with the `_comment` marker): one unit `T1` state "connect",
`vender ["B17260000A2100003000000000F0000100000000", "B17260276A21010010FFFFFF0110000101000000", "B17260000A21000010E53935001C000102000000", "unknown"]`,
`material_type ["100003","101001","100001","100001"]`, `color_value ["0000000","0FFFFFF","0E53935","01E88E5"]`,
`remain_len ["210","275","28","330"]`, wrapped as `{"result": {"status": {"box": {"state": "connect", "T1": {...}}}}}`.

`seed_demo(conn, bus)`: only if there are no spools. Create spools (ids become 100..104):
100 preset 3 "#000000" "Black" 640 g; 101 preset 6 "#FFFFFF" "White" 820 g; 102 preset 1 "#E53935" "Red" 85 g;
103 preset 10 "#1E88E5" "Blue" 1000 g; 104 preset 13 "#FFFFFF" "White" 300 g location "Shelf".
Then run two prints through a `UsageEngine`: "benchy_petg.gcode" (gcode text
`; filament used [g] = 12.50`, slot 1 -> spool 100, finish "complete") and "logo_multi.gcode"
(`; filament used [g] = 20.00, 8.00`, slots {1: 100, 2: 101}, finish "cancelled" at 0.4).
Spool 103 has no tag in the demo box, so the matcher's fallback links it (shows the fallback works).

### 5.11 App wiring (`spoolsync/app.py`)

`create_app(config_path=None)`: load config; `app.state.cfg`, `app.state.config_path`,
`app.state.db_path`, `app.state.bus = EventBus()`, `app.state.hub = WsHub()` (SPEC 6.2, subscribed to the bus).
Lifespan (`@asynccontextmanager`): open `conn = db.connect(db_path)`, `seed_presets`, `seed_demo` if
`cfg["demo"]`; `adapter = make_adapter(cfg)`; `engine = UsageEngine(conn, bus, archive_at_g=cfg["spools"]["archive_at_g"])`;
`watcher = Watcher(adapter, conn, bus, engine)`; store all on app.state; `hub.loop = asyncio.get_running_loop()`;
`await asyncio.to_thread(watcher.tick)` once (so the dashboard has slots at first load); start a task:
`while True: await asyncio.sleep(poll_seconds); try: await asyncio.to_thread(watcher.tick) except Exception as e: print("watcher error:", e)`.
On shutdown cancel the task and close conn. Include `api.router`, the `/ws` route, then mount `site/` last.
Token middleware: if `cfg["api"]["token"]` and path starts with `/api/` and path != `/api/health`, require
`Authorization: Bearer <token>` else 401 JSON `{"detail": "bad token"}`.
Request DB access: dependency `get_conn(request)` yields `db.connect(request.app.state.db_path)` and closes it.

## 6. API (`spoolsync/api.py`, `APIRouter(prefix="/api")`)

JSON in/out. Errors: `HTTPException(404, "spool not found")`, `ValueError` -> 400 with its message.

| Method | Path | Body / query | Returns |
| --- | --- | --- | --- |
| GET | /api/health | | `{"ok": true, "version": "0.1.0"}` |
| GET | /api/slots | | list of `{slot_no, label, present, material_code, colour_hex, spool (dict or null), needs_match}`; slots 1..n then 0; needs_match = present and spool null |
| PUT | /api/slots/{slot_no} | `{"spool_id": int or null}` | that slot (manual assignment) |
| GET | /api/spools | `material, brand, low=0/1, archived=0/1, q` | list of spool dicts |
| POST | /api/spools | create_spool kwargs | spool dict, status 201 |
| GET | /api/spools/by-tag/{serial} | | spool dict or 404 (declare before /{spool_id}) |
| GET | /api/spools/{id} | | spool dict |
| PATCH | /api/spools/{id} | update_spool fields | spool dict |
| DELETE | /api/spools/{id} | | archived spool dict |
| POST | /api/spools/{id}/weigh | `{"gross_g": float}` | spool dict |
| GET | /api/spools/{id}/usage | | spool_usage list |
| GET | /api/spools/by-uid/{uid} | | spool dict or 404 (v2; declare before /{spool_id}) |
| POST | /api/spools/{id}/tag-payload | `{"uid": "60EA1221"}` (optional) | `{spool_id, plain, encrypted_hex, blocks: {"4": hex32, "5": .., "6": ..}, key_a_hex (or null), key_b_hex (or null), trailer_hex (or null)}`; when uid given: `blocks["7"] = trailer_hex = sector_trailer(uid).hex()`, `key_b_hex = key_a_hex`, and tag_uid is stored. Without uid: no "7" key, the three key fields null. Hex is lowercase. Bad uid hex -> 400 |
| PATCH | /api/presets/{id} | `{cfs_material_code?, cfs_vendor_code?, cfs_verified?}` | preset dict (v2; `update_preset_codes`) |
| GET | /api/qr | `url` (required) | `{"text": str, "matrix": [[0/1, ...], ...]}` (v2, SPEC 14.3) |
| GET | /api/presets | | list |
| POST | /api/presets | preset fields | preset, 201 |
| GET | /api/presets/export | | list of presets without id (download JSON) |
| POST | /api/presets/import | list of preset dicts | `{"imported": n}` |
| GET | /api/prints | `limit=50` | `[{id, filename, started_at, ended_at, state, progress, estimated, usage_known, usage: [{spool_id, label, slot_no, grams, source}]}]` newest first |
| POST | /api/check | `{"grams": [12.3, 0, 5.1]}` (per filament, slicer order) | `{"ok": bool, "slots": [{slot_no, label, needed_g, remaining_g, enough, spool_label}]}` only for grams > 0; slot mapping via `filament_to_slot`; empty slot -> remaining_g 0, spool_label "Empty slot", enough false |
| GET | /api/printer | | `{adapter, host, port, connected, state, filename, progress, camera_url, current: engine.status()}` from the watcher's last snapshot |
| GET | /api/settings | | `{printer, camera, spools, api}` from cfg |
| PUT | /api/settings | partial dict of those 4 sections | merge allowed keys (printer.adapter/host/port/poll_seconds, camera.go2rtc_url, spools.low_threshold_g, api.token), `save_config`, return `{"saved": true, "restart_required": true}` |

### 6.2 WebSocket `/ws` (in app.py)

```python
class WsHub:
    def __init__(self): self.queues = set(); self.loop = None
    def publish(self, name, data):          # subscribed to the EventBus; may run in a worker thread
        if self.loop is None: return
        for q in list(self.queues):
            self.loop.call_soon_threadsafe(q.put_nowait, {"type": name, "data": data})
```
Endpoint: accept, add a new `asyncio.Queue` to hub.queues, send `{"type": "hello"}`, then loop
`await websocket.send_json(await q.get())`; on `WebSocketDisconnect` (or any exception) remove the queue.

## 7. Web UI (`site/`)

### 7.1 Design (put in `site/css/style.css`)

```css
:root { --bg:#14161a; --surface:#1d2026; --surface-2:#262a32; --border:#323743; --text:#e6e8ec;
  --muted:#9aa1ad; --accent:#22b8cf; --ok:#3fb950; --warn:#d29922; --danger:#f85149;
  --radius:10px; --gap:16px; --font:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }
```
Body: bg `--bg`, text `--text`, font 15px/1.5 `--font`, margin 0. h1 22px, h2 18px, small/meta 13px `--muted`.
Top bar `.topbar`: height 56px, bg `--surface`, bottom border, flex, padding 0 16px; `.brand` bold 18px
`--accent`; `.nav a` 14px `--muted`, padding 8px 10px; active link = `body[data-page=X] [data-nav=X]` colour `--text`
with 2px bottom border `--accent`. Below 760px the nav scrolls horizontally (`overflow-x:auto; white-space:nowrap`)
and the top bar wraps (height auto). `.container`: max-width 1200px, margin auto, padding 16px.
`.card`: bg `--surface`, 1px border `--border`, radius `--radius`, padding 16px. Buttons `.btn`: bg `--surface-2`,
border, radius 8px, padding 8px 14px, colour `--text`; `.btn.primary` bg `--accent` colour #0b1215.
Inputs/selects: bg `--surface-2`, border, radius 6px, padding 8px, colour `--text`, width 100% in forms.
`.bar` (8px high, bg `--surface-2`, radius 4px) with `.bar > span` (height 100%, bg `--ok`; `.low` -> `--warn`).
`.badge` (12px, padding 2px 8px, radius 999px; `.warn` `--warn` bg, `.muted` `--surface-2`).
`.error-banner` (hidden when empty; bg `--danger`, colour #fff, padding 10px, radius 8px, margin-bottom 12px).
Tables: `.table-wrap {overflow-x:auto}`, table width 100%, border-collapse, td/th padding 8px, bottom border.
`<dialog>`: bg `--surface`, colour `--text`, border, radius `--radius`, width min(480px, 92vw).

### 7.2 Page template (every page; change title, `data-page`, h1 and scripts)

```html
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SpoolSync - Dashboard</title>
<link rel="icon" href="data:,">
<link rel="stylesheet" href="/css/style.css">
</head>
<body data-page="dashboard">
<header class="topbar">
  <a class="brand" href="/">SpoolSync</a>
  <nav class="nav">
    <a href="/" data-nav="dashboard">Dashboard</a>
    <a href="/spools.html" data-nav="spools">Spools</a>
    <a href="/presets.html" data-nav="presets">Presets</a>
    <a href="/history.html" data-nav="history">History</a>
    <a href="/settings.html" data-nav="settings">Settings</a>
  </nav>
</header>
<main class="container">
  <h1>Dashboard</h1>
  <div class="error-banner" id="error"></div>
  <div id="app"></div>
</main>
<script src="/js/api.js"></script>
<script src="/js/dashboard.js"></script>
</body>
</html>
```

### 7.3 `site/js/api.js` (shared, loaded first on every page that has JS)

```js
// Shared helpers for every page. Exposes window.SS.
window.SS = {
  async api(path, options = {}) {
    const headers = { "Content-Type": "application/json" };
    const token = localStorage.getItem("spoolsync_token");
    if (token) headers["Authorization"] = "Bearer " + token;
    const opts = { method: options.method || "GET", headers };
    if (options.body !== undefined) opts.body = JSON.stringify(options.body);
    const res = await fetch(path, opts);
    const data = res.status === 204 ? null : await res.json();
    if (!res.ok) throw new Error((data && data.detail) || ("HTTP " + res.status));
    return data;
  },
  el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") node.className = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    }
    for (const c of children) node.append(c instanceof Node ? c : document.createTextNode(String(c)));
    return node;
  },
  grams(g) { return g === null || g === undefined ? "?" : Math.round(g) + " g"; },
  date(iso) { return iso ? iso.replace("T", " ").slice(0, 16) : ""; },
  showError(msg) { const b = document.getElementById("error"); b.textContent = msg; },
  clearError() { document.getElementById("error").textContent = ""; },
};
```
`.error-banner:empty { display:none }`. Each page script wraps its async work in try/catch and calls
`SS.showError(e.message)`. Each page script is one IIFE: `(function () { ... load(); })();`.

### 7.4 Dashboard (`index.html`, `js/dashboard.js`)

Layout: `<section class="dash">` = grid; mobile 1 column; >= 760px `grid-template-columns: 2fr 1fr`.
**v2:** the slot text is `"620 g · " + spool.percent + "%"` and the bar width is `spool.percent + "%"`
(the API value). Delete `totalG` from dashboard_helpers.js and its test; never compute % in JS.
Left: h2 "CFS slots" + `#slots` (`.slot-grid`: `repeat(auto-fill, minmax(200px, 1fr))`, gap 16px).
Right `aside`: `.card#printer` (h2 "Printer") and `.card#camera` (h2 "Camera").
Slot card (`.card.slot`): top row = 40px round swatch (`background` = spool colour or reported
colour, 2px border `--border`) + "Slot 1A" (meta) + label (bold); then "640 g · 64%" and a `.bar`
(`.low` + badge "LOW" when spool.low). Empty slot (not present): dashed border, text "Empty".
`needs_match`: text "Unknown spool" + a `<select>` of non-archived spools + "Assign" button -> `PUT /api/slots/{n}`.
Printer card: state badge, filename, progress bar with %, and for `current.needed` a list
"Slot 1A: 12 g still needed"; adapter + connected as meta text. Camera card: if `camera_url` -> `<iframe src=...>`
(width 100%, aspect-ratio 16/9, border 0); else meta text "Camera not configured - set it in Settings."
Data: load `/api/slots` + `/api/printer`. Live: open `new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws")`;
on any message (except "hello") reload both (debounce 300 ms). On `close`, fall back to `setInterval(load, 10000)`.
Do not add an `onerror` that logs.

### 7.5 Spools (`spools.html`, `js/spools.js`)

Toolbar (flex, wrap, gap 8px): search input (`q`), material select, brand select (options from presets),
checkbox "Low only", checkbox "Archived", button `.btn.primary` "Add spool". Table columns: swatch, label, material,
remaining (g + small bar), %, location, actions (Weigh, Edit, Archive). **v2:** % cell and bar width both use
`spool.percent` (remaining / preset net weight). The table sits in `<div class="table-wrap">` so at 390px it
scrolls sideways instead of cutting off the actions column. Reload on any filter change.
Dialogs (`<dialog>` + `<form>`, `showModal()`, Cancel button closes): **Add** (preset select, colour
`<input type=color>` defaulting to the preset colour, colour name, remaining g defaulting to net weight,
location, notes) -> POST; **Weigh** ("Gross weight on the scale (g)") -> POST weigh; **Edit** (colour,
colour name, location, notes, low threshold) -> PATCH. Archive: `confirm()` then DELETE.

### 7.6 Presets (`presets.html`, `js/presets.js`)

Table: name, brand, material, density, net g, empty spool g (`spool_weight_g`), nozzle/bed temp, CFS material/vendor code, colour swatch.
**v2:** read the exact API keys (`net_weight_g`, `spool_weight_g`, `cfs_material_code`, ...) - no fallback key lists.
The CFS code cell shows `"101001 / 0276"` plus, when `cfs_verified` is false, `<span class="badge warn" title="Code is a guess - check it on the printer">Unverified</span>`
(verified rows get `<span class="badge muted">Verified</span>`). Each row gets an "Edit code" `.btn` that opens a
`<dialog>` with a `<form>`: material code input (maxlength 6), vendor code input (maxlength 4), checkbox
"Verified on my printer", Save -> `PATCH /api/presets/{id}`, then reload; a 400 shows in `.error-banner`.
Buttons: "Add preset" (dialog with every preset field) -> POST; `<a class="btn" href="/api/presets/export" download="presets.json">Export JSON</a>`;
"Import JSON" = `<input type=file accept=".json">` -> read text, `JSON.parse`, POST /api/presets/import, reload.

### 7.7 History (`history.html`, `js/history.js`)

Table of `/api/prints`: started, file, state badge, usage list ("Sunlu PETG Black: 12.5 g"), badge "estimated"
when estimated, and when `usage_known` is 0 the text "grams unknown - weigh the spool" in `--warn`.
Below: card "Spool usage": a spool `<select>`; on change GET `/api/spools/{id}/usage` and draw an inline SVG
bar chart (viewBox `0 0 600 160`, width 100%; one bar per row, oldest left, max 20 bars, height scaled to the
largest |grams|, bars `--accent`, manual rows `--muted`, grams as text above each bar, 11px).

### 7.8 Settings (`settings.html`, `js/settings.js`)

Card "Printer": adapter select (fake/moonraker/creality_ws), host, port (0 = auto), poll seconds.
Card "Camera": go2rtc URL. Card "Spools": default low threshold. Card "API": token (also saved to
`localStorage.spoolsync_token`). "Save" -> PUT /api/settings -> message "Saved. Restart SpoolSync to apply
printer changes." Card "Status" from /api/printer: adapter, host:port, connected, state. **v2:** host:port shows
`printer.host + ":" + printer.port` from /api/printer (currently shows "Host: 0" - wrong).
**v2 card "Connect the app"** (SPEC 14.3): input "Server URL for the app" (default `location.origin`),
an `<svg id="qr">` QR code, and meta text "Scan with the phone camera to connect the SpoolSync app."
**v2 CSS:** add `*, *::before, *::after { box-sizing: border-box; }` at the top of style.css (at 390px
inputs currently overflow their cards).

## 8. Tools

### 8.1 `tools/probe_k2.py` (Phase 0; stdlib only - urllib, json, argparse)

`python3 tools/probe_k2.py <printer-ip> [--out probe_output]`. Never run in tests against a network.
Functions (`fetch(url, headers=None) -> (status:int, body:bytes)` is injectable for tests):
`find_port(host, fetch, ports=(7125, 4408)) -> int | None` (first port whose `/server/info` returns 200);
`main(argv, fetch=None) -> int`. Steps: find port (none -> print "No Moonraker on 7125 or 4408", return 2);
save `server_info.json`, `objects_list.json` (`/printer/objects/list`), `query_raw.json`
(`/printer/objects/query?box&print_stats&virtual_sdcard`) and `box.json`, `print_stats.json`,
`virtual_sdcard.json` (each sub-object); filename = print_stats.filename, else newest file from
`/server/files/list?root=gcodes` (max `modified`); download it with `Range: bytes=0-262143` -> first 300 lines
to `gcode_head.txt`, and `Range: bytes=-262144` -> last 300 lines to `gcode_tail.txt`; write `summary.txt`
(port, which steps worked, whether box has `T1` or `slots`, whether any 40-char tag record was seen). Return 0.
Tests: fake fetch dict keyed by URL; assert files written to `tmp_path` and port fallback to 4408.

### 8.2 `orca/spoolsync-check.py` (Orca post-processing; stdlib only)

Orca setting: `python3 /path/spoolsync-check.py --server http://<lxc-ip>:8000;` (Orca appends the G-code path).
Args: `gcode_path`, `--server` (default env `SPOOLSYNC_URL` or `http://127.0.0.1:8000`), `--token`, `--warn-only`.
Own small parser (same two regexes as SPEC 5.2; it must not import spoolsync). No grams -> exit 0.
`post_json(url, payload, token) -> dict` (urllib, timeout 5, injectable). Any connection error -> exit 0 silently.
Short slots -> print one line each to stderr: `Slot 2 (Sunlu PETG Black) has 120 g, print needs 180 g`
then exit 1, or exit 0 with `WARNING: ` prefix when `--warn-only`. `main(argv, post_json=None) -> int`.
Tests load the file with `importlib.util.spec_from_file_location` (hyphenated name).

## 9. Run and deploy

`serve.sh` (exact):
```bash
#!/usr/bin/env bash
cd "$(dirname "$0")"
PY=.venv/bin/python; [[ -x $PY ]] || PY=python3
exec $PY -m uvicorn spoolsync.app:app --host "${SPOOLSYNC_HOST:-127.0.0.1}" --port 8000
```
`Dockerfile` (exact):
```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV SPOOLSYNC_HOST=0.0.0.0
VOLUME /app/data
EXPOSE 8000
CMD ["sh", "-c", "python -m uvicorn spoolsync.app:app --host $SPOOLSYNC_HOST --port 8000"]
```
`README.md` sections: What it is; Quick start (venv + `./serve.sh`); Proxmox LXC install (Debian 12:
`apt install python3-venv git`, clone, venv, `pip install -r requirements.txt`, edit config.yaml: `demo: false`,
`printer.adapter: moonraker`, `printer.host`; a systemd unit running serve.sh with `SPOOLSYNC_HOST=0.0.0.0`);
Docker; Phase 0 probe (`python3 tools/probe_k2.py <ip>`, send `probe_output/` back); Orca check script setup;
Camera via go2rtc (`webrtc:http://<K2>:8000/call/webrtc_local#format=creality`); Swap points table (SPEC 11).

## 10. Tests and check.sh

pytest files in `tests/` (each milestone names its own). `tests/conftest.py` provides `conn` (tmp DB, migrated,
presets seeded), `client` (TestClient on `create_app(tmp config)` with `demo: false`, adapter fake,
`poll_seconds: 3600`, DB in tmp_path, used as `with TestClient(app) as c:`), and an autouse fixture that
blocks non-local sockets. check.sh: venv + `pip install -r requirements.txt`, pytest, fixture-marker check,
seam greps (rule 2), then the browser check loads every page at 1280px and 390px and fails on any console
error or failed request. v2: grep that `spoolsync/orca_proxy.py` never buffers (SPEC 14.2), and when
`android/app/build.gradle.kts` exists: source `tools/android_env.sh`, `cd android && ./gradlew assembleDebug
testDebugUnitTest` must pass.

## 11. Swap points (unconfirmed guesses - keep each in ONE place)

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

## 12. Stretch goals (only after milestones 1-15 are done; 1, 2 and 4 are now SPEC 14)

1. Android app (Kotlin + Compose in `/android`): Scan, New spool, Spool detail, Inventory, Presets;
   gets bytes from `POST /api/spools/{id}/tag-payload`, writes blocks 4-6 with MifareClassic, reads back.
2. Orca Device-tab passthrough proxy (`spoolsync/orca_proxy.py`, streamed, only when `orca_proxy.enabled`).
3. Moonraker WebSocket `printer.objects.subscribe` instead of polling.
4. Settings: QR code (server URL + token) for the app.
5. Orca filament preset export (`Sunlu PETG Black · 320 g`).
6. MQTT / Home Assistant subscriber on the EventBus.

## 13. Research notes

- MakaiView/cfs-programmer (MIT): 48-char ASCII payload in sector 1 blocks 4-6; AES-128 per 16-byte
  block, zero IV; Key A = first 6 bytes of AES(u_key, UID repeated to 16 bytes). Its firmware encrypts
  with u_key but decrypts with d_key, and TAG_FORMAT.md says d_key - hence the PAYLOAD_KEY swap point.
- HelixScreen `docs/devel/printer-research/CREALITY_CFS_K2_INTERNALS.md`: stock `box` has units T1-T4 with
  4-element arrays `vender`, `remain_len`, `color_value` ("0RRGGBB"), `material_type` ("101001" = Hyper PLA,
  "106002" = Hyper PETG, "100001" = generic PLA); `vender[i]` is the 40-char tag record (serial at 29-34,
  stock spools "000001"), "unknown" = untagged, "none" = empty. A community Kalico port uses a flat `slots`
  list with "#RRGGBB" colours. `state` reads "disconnect" ~30 s after boot.
- OrcaSlicer G-code usage lines could not be verified from source tonight; the parser accepts both known
  variants and the Phase 0 probe saves head and tail of a real file to settle it.

## 14. v2 features (second night - from the user's FEEDBACK.md; user feedback beats older sections)

Rules that still apply: never connect to the printer, a phone or the internet in tests (fixtures, fakes,
127.0.0.1 only); swap-point seams (SPEC 11); one milestone = one commit (the orchestrator commits).

### 14.1 Percent = remaining / full spool
See SPEC 5.1 (`full_g`, `percent`), 7.4 and 7.5. Demo spool 100 (Sunlu PETG, 620 g left) shows **62%**;
demo spool 102 (Sunlu PLA Red, 85 g) shows 9%.

### 14.2 Orca Device-tab passthrough proxy (`spoolsync/orca_proxy.py`)

Orca's Device tab (printer host type Moonraker/Klipper, host = `<lxc-ip>:8000`) loads `/` in its web view
and talks to the host with Moonraker + OctoPrint-compatible calls. SpoolSync answers `/` with its own
dashboard (the static site, as now) and forwards everything Orca needs to the real printer unchanged.

```python
PROXY_PREFIXES = ("/server/", "/printer/", "/machine/", "/access/")
PROXY_EXACT = ("/api/version", "/api/files/local", "/websocket")   # /websocket: see below
HOP_HEADERS = {"host", "connection", "keep-alive", "transfer-encoding", "te", "trailer",
               "upgrade", "proxy-authorization", "proxy-authenticate"}

def printer_base_url(cfg) -> str          # f"http://{host}:{port}"; port = printer.port or config.MOONRAKER_PORTS[0]
def make_router(base_url: str, transport: httpx.AsyncBaseTransport | None = None) -> APIRouter
```
- Routes (all methods GET/POST/PUT/DELETE): `/server/{path:path}`, `/printer/{path:path}`,
  `/machine/{path:path}`, `/access/{path:path}`, `/api/version`, `/api/files/local`. Each calls one
  `async def _forward(request, base_url, client) -> StreamingResponse`.
- `_forward`: build the upstream URL `base_url + request.url.path` (+ `"?" + request.url.query` if any);
  copy request headers except HOP_HEADERS and `accept-encoding` (we relay raw bytes; keep `content-length` and `content-type`); send
  `client.build_request(method, url, headers=..., content=request.stream())` with
  `await client.send(req, stream=True)`; return `StreamingResponse(upstream.aiter_raw(),
  status_code=upstream.status_code, headers=<upstream headers minus HOP_HEADERS and content-encoding>,
  background=BackgroundTask(upstream.aclose))`. Upstream connect error -> `JSONResponse({"error": "printer unreachable"}, 502)`.
- **Never buffer:** orca_proxy.py must not contain `.body()`, `.json()`, `.form()`, `.read()` or `aread`
  (check.sh greps). The 50 MB upload must flow through as a stream.
- One shared `httpx.AsyncClient(timeout=httpx.Timeout(30, read=None), transport=transport)` created in
  `make_router` and closed in the app lifespan shutdown.
- `/websocket` (Moonraker JSON-RPC) is NOT proxied tonight (would need a WS bridge); note it in README.
- Wiring in `create_app`: only when `cfg["orca_proxy"]["enabled"]` is true, `app.include_router(
  orca_proxy.make_router(orca_proxy.printer_base_url(cfg)))` BEFORE `app.include_router(api.router)` (so
  `/api/version` and `/api/files/local` win) and before the static mount. Disabled (default) -> those paths 404.
- Ports come only from `config.MOONRAKER_PORTS` (no `7125` literal in orca_proxy.py - check.sh greps).
- Tests `tests/test_orca_proxy.py`: a fake Moonraker = stdlib `http.server.ThreadingHTTPServer` on
  `("127.0.0.1", 0)` in a daemon thread (fixture `fake_moonraker` yields its port, shuts down after).
  Handlers: `GET /server/info` -> `{"result": {"klippy_state": "ready"}}`; `GET /api/version` ->
  `{"server": "1.1.0", "api": "0.1", "text": "OctoPrint 1.1.0"}`; `GET /printer/objects/query` echoes the query
  string; `POST /server/files/upload` and `POST /api/files/local` read exactly Content-Length bytes in 1 MiB
  pieces, sha256 them and reply `{"bytes": n, "sha256": hex}` with status 201. The client = `TestClient` on
  `create_app(tmp config)` with `orca_proxy.enabled: true`, `printer.host: 127.0.0.1`, `printer.port: <fake port>`,
  adapter fake, demo false. Tests: GET /server/info passthrough (status + JSON); query string kept;
  /api/version passthrough; **50 MB upload**: body = `bytes(range(256)) * (50 * 1024 * 1024 // 256)` POSTed
  to `/server/files/upload` -> 201 and the sha256/bytes match; `/` still returns the dashboard HTML;
  `/api/health` still works; with `orca_proxy.enabled: false` GET /server/info -> 404; printer down
  (port of a closed socket) -> 502.

### 14.3 Settings QR code

- `requirements.txt` adds `qrcode>=7.4` (pure Python; we only use `get_matrix()`, no PIL).
- `spoolsync/qr.py`: `app_link(url: str, token: str) -> str` =
  `"spoolsync://connect?" + urllib.parse.urlencode({"url": url, "token": token})`;
  `qr_matrix(text: str) -> list[list[int]]` = `qrcode.QRCode(border=4, error_correction=ERROR_CORRECT_M)`,
  `add_data(text)`, `make(fit=True)`, `get_matrix()` mapped to 0/1.
- `GET /api/qr?url=...` -> `{"text": app_link(url, cfg api.token), "matrix": qr_matrix(text)}`; missing/empty
  url -> 400 "url required". Behind the same token auth as the rest of /api.
- settings.js: card "Connect the app" (SPEC 7.8). On load and on input change (debounce 300 ms) fetch
  `/api/qr?url=` + encodeURIComponent(value) via the shared api.js helper, then draw into `<svg id="qr">`
  with `document.createElementNS("http://www.w3.org/2000/svg", "rect")`: viewBox `0 0 n n`, width 220,
  white background rect, one black 1x1 rect per 1 cell, `shape-rendering="crispEdges"`. Below it a meta
  line with the text (token shown as `****` if non-empty). No innerHTML.
- Tests `tests/test_qr.py`: app_link encodes url + token; matrix is square, side = 21 + 4k + 8 for some k >= 0,
  only 0/1; GET /api/qr without url -> 400; with url -> text contains `url=http%3A%2F%2F`.

### 14.4 Android app (`/android`, Kotlin + Jetpack Compose)

Toolchain is ALREADY installed by `tools/setup_android_sdk.sh` (JDK 17, SDK android-34, build-tools 34.0.0,
Gradle 8.7 wrapper `android/gradlew` + `android/gradle/wrapper/*` - do not edit or regenerate those).
check.sh sources `tools/android_env.sh` and runs `cd android && ./gradlew assembleDebug testDebugUnitTest`.
The versions below were test-built on this machine - copy them EXACTLY; do not upgrade anything.

`android/settings.gradle.kts`:
```kotlin
pluginManagement {
    repositories { google(); mavenCentral(); gradlePluginPortal() }
}
dependencyResolutionManagement {
    repositories { google(); mavenCentral() }
}
rootProject.name = "SpoolSync"
include(":app")
```
`android/build.gradle.kts`:
```kotlin
plugins {
    id("com.android.application") version "8.5.2" apply false
    id("org.jetbrains.kotlin.android") version "1.9.24" apply false
    id("org.jetbrains.kotlin.plugin.serialization") version "1.9.24" apply false
}
```
`android/gradle.properties`:
```
org.gradle.jvmargs=-Xmx2g -Dfile.encoding=UTF-8
android.useAndroidX=true
kotlin.code.style=official
android.nonTransitiveRClass=true
```
`android/app/build.gradle.kts`:
```kotlin
plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.serialization")
}

android {
    namespace = "com.spoolsync.app"
    compileSdk = 34
    defaultConfig {
        applicationId = "com.spoolsync.app"
        minSdk = 26
        targetSdk = 34
        versionCode = 1
        versionName = "0.1.0"
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true }
    composeOptions { kotlinCompilerExtensionVersion = "1.5.14" }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.06.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.activity:activity-compose:1.9.0")
    implementation("androidx.navigation:navigation-compose:2.7.7")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.6.3")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
    testImplementation("junit:junit:4.13.2")
}
```
`android/app/src/main/AndroidManifest.xml`: permissions `INTERNET`, `NFC`; `<uses-feature
android:name="android.hardware.nfc" android:required="false"/>`; application `android:label="SpoolSync"`,
`android:usesCleartextTraffic="true"` (LAN http), theme `@android:style/Theme.Material.NoActionBar`;
one exported `.MainActivity` with the MAIN/LAUNCHER intent filter AND a second intent filter
(action VIEW, categories DEFAULT + BROWSABLE, `<data android:scheme="spoolsync" android:host="connect"/>`)
so scanning the Settings QR with the phone camera opens the app; MainActivity passes `intent.data` to
`parseConnectLink` and saves url + token to Prefs (also in `onNewIntent`).

Package `com.spoolsync.app`, sources in `android/app/src/main/java/com/spoolsync/app/`, unit tests in
`android/app/src/test/java/com/spoolsync/app/` (plain JVM JUnit 4 - NO android.* imports in tested
classes; `org.json` is a stub on the JVM, so use kotlinx.serialization).

Files (pure Kotlin = unit-tested; NFC/UI = thin):
- `Hex.kt` (pure): `fun hexToBytes(s: String): ByteArray` (ignores spaces, case-insensitive, odd length ->
  IllegalArgumentException), `fun ByteArray.toHex(): String` (uppercase).
- `Models.kt` (pure): `@Serializable` data classes with the EXACT server JSON names (use `@SerialName`
  for snake_case): `Spool(id, preset_id, label, colour_hex, colour_name, remaining_g, full_g, percent, low,
  tag_uid?, serial, location, archived)`, `Preset(id, name, brand, material, colour_hex, net_weight_g,
  spool_weight_g, cfs_material_code, cfs_vendor_code, cfs_verified)`, `TagPayload(spool_id, plain,
  blocks: Map<String,String>, key_a_hex?, key_b_hex?, trailer_hex?)`, `NewSpool(preset_id, colour_hex,
  colour_name, remaining_g, location)`. One shared `val Json = Json { ignoreUnknownKeys = true }`.
- `MifareIo.kt` (pure interface): `fun authA(sector: Int, key: ByteArray): Boolean`,
  `fun read(block: Int): ByteArray`, `fun write(block: Int, data: ByteArray)`.
- `TagWriter.kt` (pure): `class TagWriter(private val io: MifareIo)`;
  `fun write(payload: TagPayload, uid: ByteArray): WriteResult` where
  `sealed class WriteResult { object Ok; data class Failed(val step: String, val message: String) }`.
  Steps, in order:
  1. `blocks` must have "4","5","6","7" (16 bytes each after hexToBytes) else Failed("payload", ...).
     derived = `hexToBytes(payload.key_a_hex!!)` (6 bytes); also check `trailer[0..6] == derived`.
  2. auth sector 1: try `DEFAULT_KEY = FFFFFFFFFFFF` (blank tag) first, then `derived` (already written).
     Neither -> Failed("auth", "Tag uses an unknown key").
  3. write blocks 4, 5, 6, then block 7 (trailer LAST - after it the key is `derived`).
  4. re-auth sector 1 with `derived` (failure -> Failed("verify-auth", ...)), read 4, 5, 6 and compare with
     what was written; mismatch -> Failed("verify", "Block N differs").
  5. Ok. Any exception from io -> Failed(<current step>, e.message ?: "I/O error").
- `FakeMifare` in the test dir: 64 blocks of 16 zero bytes, `keyA` starting at DEFAULT_KEY; authA true iff key
  matches; read/write throw IllegalStateException if not authenticated; writing block 7 sets keyA =
  data[0..6] and drops the auth. Tests: blank tag -> Ok and blocks 4-7 hold the payload; already-written tag
  (keyA = derived) -> Ok; unknown key -> Failed("auth"); a fake that corrupts block 5 on read -> Failed("verify");
  missing block "7" -> Failed("payload").
- `ApiClient.kt` (pure; `HttpURLConnection` behind `fun interface Http { fun call(method: String, url: String,
  token: String, body: String?): Pair<Int, String> }`): `class ApiClient(baseUrl, token, http)` with
  `spools()`, `spool(id)`, `spoolByUid(uid)` (404 -> null), `presets()`, `createSpool(NewSpool)`,
  `tagPayload(id, uidHex)`. Header `Authorization: Bearer <token>` only when token non-empty. Non-2xx ->
  `ApiException(code, body)`. `fun parseConnectLink(link: String): Pair<String, String>?` reads the
  `spoolsync://connect?url=..&token=..` QR text (SPEC 14.3). Tests use a fake Http and JSON strings copied
  from real `/api/spools` output (spool 100 of the demo).
- `NfcSession.kt` (thin, android): wraps `android.nfc.tech.MifareClassic` as a `MifareIo`
  (`authenticateSectorWithKeyA`, `readBlock`, `writeBlock`); `MainActivity` enables
  `NfcAdapter.enableReaderMode(this, cb, FLAG_READER_NFC_A or FLAG_READER_SKIP_NDEF_CHECK, null)` in onResume,
  disables in onPause, and passes the `Tag` to the current screen via a `MutableStateFlow<Tag?>`.
- `Prefs.kt` (thin): server URL + token in SharedPreferences.
- Screens (`ui/*.kt`, Material3, bottom NavigationBar with Inventory / Presets / Scan / Settings):
  **Inventory** (list from `spools()`: colour dot, label, "620 g · 62%", LinearProgressIndicator; tap ->
  Spool detail; FAB "New spool"); **Spool detail** (fields + button "Write tag" -> Scan in write mode for
  that spool); **New spool** (preset dropdown, colour hex, colour name, grams defaulting to net weight,
  location -> createSpool -> Spool detail); **Presets** (list with an "Unverified" chip when
  `!cfs_verified`); **Scan** (read mode: tap tag -> UID -> `spoolByUid` -> open detail or "Unknown tag";
  write mode: tap tag -> `tagPayload(id, uid)` -> TagWriter.write -> "Tag written" or the Failed
  message); **Settings** (server URL + token text fields, a "Paste connect link" field using
  `parseConnectLink`, Save). Network calls run on `Dispatchers.IO`.
- No in-app QR scanner library: the phone's camera app reads the QR and opens the `spoolsync://connect` link.

## 15. v3 review fixes (third night - from a code review; beats older sections where they differ)

Not testable on hardware yet (the user has no CFS). Do NOT change usage.filament_to_slot or the
stock-schema loaded_slot: the slot-mapping guess stays until real probe data exists.

### 15.1 Already applied by the reviewer (milestone 36 only verifies)
- Token middleware (app.py): when `orca_proxy.enabled`, the `/api/*` paths in `orca_proxy.PROXY_EXACT`
  (`/api/version`, `/api/files/local`) skip the Bearer check - Orca cannot send our token. Off -> unchanged.
- `TagBody` gains `link: bool = True`. `POST /api/spools/{id}/tag-payload` with `link: false` returns the
  same payload but does NOT save `tag_uid`. New `POST /api/spools/{id}/tag-link` `{"uid"}` saves it
  (400 no/bad uid, 404 no spool) and returns the spool dict.
- Android: `tagPayload(id, uid)` sends `{"uid", "link": false}`; ScanScreen checks `MifareClassic.get`
  before any network call and calls `linkTag(id, uid)` only after `WriteResult.Ok`.

### 15.2 Tag inspector (milestone 37)
Purpose: the user taps a genuine Creality Hyper PLA tag with the phone (no CFS needed) and sees which
payload key decrypts it to valid text - this settles the SPEC 11 `PAYLOAD_KEY` guess and the
`derive_key_a` vector (if auth with the derived key fails, the U_KEY derivation is wrong).

## 16. v4 (fourth night - from the user's requests on 2026-11-19; beats older sections where they differ)

Real printer data now exists: `tests/fixtures/real/k2_box_no_cfs.json` is the user's stock K2 with NO CFS attached
(box `state: "disconnect"`, units T1-T4 with `state: "None"` and every array `"-1"`, plus top-level `map`
{"T1A": "T1A", ...}, `filament: 1`, `auto_refill: 1`). `parse_box` already returns 0 slots for it - keep that.
Real K2 objects (from objects/list): `extruder`, `heater_bed`, `temperature_sensor chamber_temp`,
`temperature_fan chamber_fan`, `output_pin LED` (the light, next to the camera), `output_pin fan0..2`, `toolhead`,
`print_stats`. There is NO chamber heater. Real G-code (Creality Print/Orca for K2) parses with the existing
`parse_gcode_usage` (`grams` has one entry per project filament, unused ones are 0.0).

Rule change: SpoolSync was read-only. From v4 the ONLY code that writes to the printer is `spoolsync/control.py`
(SPEC 16.6) via `PrinterAdapter.run_gcode`. Tests still never touch the network.

### 16.1 Migration 3 (APPEND to MIGRATIONS; never edit 1 or 2)
```sql
CREATE TABLE storage_groups (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
  protection TEXT NOT NULL DEFAULT 'exposed' CHECK (protection IN ('drying','sealed','container','exposed')),
  sort INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE storage_slots (id INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id INTEGER REFERENCES storage_groups(id) ON DELETE CASCADE,
  name TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 1,
  protection TEXT CHECK (protection IS NULL OR protection IN ('drying','sealed','container','exposed')),
  spool_id INTEGER UNIQUE REFERENCES spools(id), created_at TEXT NOT NULL);
ALTER TABLE spools ADD COLUMN home_slot_id INTEGER REFERENCES storage_slots(id);
ALTER TABLE spools ADD COLUMN moisture REAL NOT NULL DEFAULT 0;
ALTER TABLE spools ADD COLUMN moisture_updated_at TEXT;
ALTER TABLE spools ADD COLUMN dried_at TEXT;
ALTER TABLE presets ADD COLUMN moisture_rate REAL;
ALTER TABLE prints ADD COLUMN box_meta TEXT NOT NULL DEFAULT '';
```
- A group = a box/dryer with N numbered slots (the user's "S4" = group with 4 slots, protection `drying`).
  A standalone slot = `storage_slots` row with `group_id NULL` (e.g. "TPU holder", above the printer).
- A slot's effective protection = its own `protection` if not NULL, else its group's, else `exposed`.
- Where a spool is (exactly one of): a storage slot (`storage_slots.spool_id`), loaded on the printer's external
  feed (`slots` row printer 1, `slot_no 0`), a CFS slot (`slots` slot_no 1-16), or nowhere ("unplaced").
  The old free-text `spools.location` stays as a plain note; the UI shows the storage place instead.

### 16.2 `spoolsync/storage.py` (all functions take `conn` first, return plain dicts)
- `create_group(conn, name, slots: int, protection="exposed") -> dict`: 1 <= slots <= 32, makes slots named
  "1".."N" with position 1..N. Duplicate name -> ValueError.
- `add_group_slot(conn, group_id) -> dict` (next position, name = str(position)); `update_group(conn, id, name=None,
  protection=None)`; `delete_group(conn, id)` -> ValueError("group not empty") if any slot holds a spool.
- `create_slot(conn, name, protection="exposed") -> dict` (standalone); `update_slot(conn, id, name=None,
  protection=None)`; `delete_slot(conn, id)` -> ValueError("slot not empty") if it holds a spool.
- `list_storage(conn) -> dict`: `{"groups": [{"id","name","protection","slots": [slot...]}], "standalone": [slot...]}`
  ordered by sort/name/position; slot = `{"id","name","label","position","group_id","protection" (effective),
  "spool": inventory spool dict or None}`; label = "S4 · 3" for group slots, the slot name for standalone.
- `place_of(conn, spool_id) -> dict`: `{"kind": "storage"|"printer"|"cfs"|"none", "label", "slot_id" or None,
  "protection"}`; printer -> label "On printer", protection "exposed"; cfs -> label = `box.slot_label(n)`,
  protection "sealed"; none -> label "Unplaced", protection "exposed".
- `move_spool(conn, spool_id, slot_id: int | None) -> dict`: call `moisture.update_spool(conn, spool_id)` (and for a
  swapped spool) BEFORE changing places. Remove the spool from wherever it is (storage slot, or slot 0 if loaded).
  slot_id None -> unplaced. Target slot holding another spool -> SWAP: the other spool goes to this spool's previous
  storage slot (or unplaced if it had none). Returns `{"spool": ..., "swapped": other spool dict or None}`.
- `load_spool(conn, spool_id) -> dict`: update moisture; if another spool is loaded (slot 0) unload it first (back to
  its `home_slot_id` if that slot is free, else unplaced); set this spool's `home_slot_id` = its current storage slot
  (or keep the old one if it has none); remove it from storage; put it in `slots` slot_no 0 via the existing slot
  assignment code. `unload_spool(conn, spool_id, slot_id=None)`: to slot_id, else home_slot_id if free, else
  unplaced; clear slot 0.
- `spools.remaining_g` rules (SPEC 0 rule 4) are unchanged - storage never touches grams.

### 16.3 API additions (`spoolsync/api.py`, same token rules)
`GET /api/storage`; `POST /api/storage/groups` `{name, slots, protection}`; `PATCH /api/storage/groups/{id}`;
`POST /api/storage/groups/{id}/slots`; `DELETE /api/storage/groups/{id}`; `POST /api/storage/slots` `{name, protection}`;
`PATCH /api/storage/slots/{id}`; `DELETE /api/storage/slots/{id}`; `POST /api/spools/{id}/move` `{"slot_id": int|null}`;
`POST /api/spools/{id}/load`; `POST /api/spools/{id}/unload` `{"slot_id": int|null}`; `POST /api/spools/{id}/dried`.
ValueError -> 400 with its message, unknown id -> 404. Every spool dict (inventory `_spool_dict` callers in the API)
gains `"place": place_of(...)`, `"moisture"` (brought up to now WITHOUT writing: `moisture.current(conn, spool)`),
`"moisture_status"`. Existing `_get_slot(0)` / `_list_slots` must read the REAL slot 0 row (today slot 0 is always
returned empty - that hides the loaded spool).

### 16.4 Usage when the CFS is not connected
`UsageEngine.start(..., cfs_connected: bool = True)`. When False, every filament with grams > 0 is charged to slot 0
(the loaded spool): plan = `{0: {"grams": sum of all grams, "segments": [[slot_spools.get(0), progress]]}}`.
Watcher passes `cfs_connected = len(snap.slots) > 0` (the real no-CFS box parses to 0 slots). `/api/check` does the
same using the current slot rows (no CFS slot present -> check slot 0). With the CFS connected the old
`filament_to_slot` guess (SPEC 11) is unchanged.
At `start`, store `json.dumps(snap.box_meta)` in `prints.box_meta`: `parse_box` also returns
`"meta": {"state", "filament", "auto_refill", "map", "same_material"}` (each only if present; `{}` for None box);
`PrinterSnapshot` gains `box_meta: dict = field(default_factory=dict)`; Watcher passes it to `engine.start(...,
box_meta=snap.box_meta)`. (This records the CFS slot map on real prints so the slot-mapping guess can be fixed later.)

### 16.5 `spoolsync/moisture.py` (estimate, not a measurement - say so in the UI)
```python
MATERIAL_RATES = {"PLA": 1/30, "PLA+": 1/30, "Silk PLA": 1/30, "PETG": 1/14, "ABS": 1/21, "ASA": 1/21,
                  "TPU": 1/5, "PC": 1/7, "PA": 1/2, "Nylon": 1/2, "PVA": 1.0}   # moisture units per day, exposed
DEFAULT_RATE = 1/14
PROTECTION = {"exposed": 1.0, "container": 0.25, "sealed": 0.1}   # multiplier on the rate
DRY_PER_HOUR = 0.25        # 'drying' removes this much per hour (S4 dryer: 1.0 -> 0 in 4 h)
MAX_MOISTURE = 1.5
def rate_for(preset: dict) -> float   # preset moisture_rate if not None, else MATERIAL_RATES by material, else DEFAULT_RATE
def advance(moisture, rate_per_day, protection, hours) -> float   # drying: m - DRY_PER_HOUR*h; else m + rate*PROTECTION*h/24; clamp 0..MAX
def status(m) -> str      # m < 0.5 "dry", m < 1.0 "ok", else "needs drying"
def current(conn, spool: dict, now=None) -> float      # advance from moisture_updated_at (or created_at) to now, no write
def update_spool(conn, spool_id, now=None) -> float    # writes moisture + moisture_updated_at
def tick_all(conn, now=None) -> int                    # update every non-archived spool; returns count
def mark_dried(conn, spool_id, now=None) -> dict       # moisture 0, dried_at = moisture_updated_at = now
```
Protection comes from `storage.place_of`. App lifespan runs `tick_all` once an hour (separate asyncio task, same
try/except pattern as the watcher). `PATCH /api/presets/{id}` accepts `moisture_rate` (null = material default).
Tests: PLA exposed 30 days -> 1.0; TPU in a container 4 days -> 0.2; drying 2 h from 1.0 -> 0.5; clamp at 0 and 1.5;
moving a spool from exposed to drying accrues the exposed time first.

### 16.6 Printer control (`spoolsync/control.py` + `/api/control/*`)
`PrinterAdapter` gains `run_gcode(script: str) -> bool` and `query(objects: list[str]) -> dict | None`.
MoonrakerAdapter: `POST /printer/gcode/script` with JSON `{"script": script}` (200 -> True); `GET
/printer/objects/query?` + "&".join(quote(o) for o in objects) -> `json["result"]["status"]` (object names contain
spaces: `output_pin LED` -> `output_pin%20LED`). FakeAdapter: records scripts in `self.gcode_log`, `query` returns
`self.status` (a dict the test sets). CrealityWsAdapter: False / None.
`OBJECTS = ["print_stats", "toolhead", "extruder", "heater_bed", "temperature_sensor chamber_temp", "output_pin LED", "output_pin fan0"]`
- `status(adapter) -> dict`: `{"online", "state", "homed_axes", "position": [x,y,z], "extruder": {"temp","target"},
  "bed": {"temp","target"}, "chamber_temp", "light": bool (output_pin LED value > 0), "part_fan": 0..1}`;
  query None -> `{"online": False}`.
- `home(adapter, axes)`: "XYZ" -> `G28`, "XY" -> `G28 X Y`, "Z" -> `G28 Z`; anything else ValueError.
- `jog(adapter, axis, distance)`: axis in X/Y/Z; abs(distance) in (0.1, 1, 10, 50) (Z max 10); the axis must be in
  `homed_axes` else `ControlError(409, "home first")`; script `G91\nG1 {axis}{distance} F{6000 if X/Y else 600}\nG90`.
- `set_temp(adapter, heater, target)`: heater "extruder" (0-300) -> `M104 S{t}`, "bed" (0-100) -> `M140 S{t}`; out of
  range -> ValueError. Allowed while printing.
- `set_light(adapter, on)`: `SET_PIN PIN=LED VALUE=1` / `VALUE=0`. Always allowed.
- `run_macro(adapter, cfg, name)`: runs `cfg["control"]["macros"]` entry `{"name", "gcode"}` by name; unknown -> ValueError.
- home, jog and run_macro raise `ControlError(409, "printer is busy")` when print_stats.state is printing or paused.
Config DEFAULTS gains `"control": {"enabled": True, "macros": [{"name": "Motors off", "gcode": "M84"}]}`; when
`enabled` is false every `/api/control/*` route returns 404.
Routes: `GET /api/control/status`; `POST /api/control/home {axes}`; `/jog {axis, distance}`; `/temp {heater, target}`;
`/light {on}`; `/macro {name}`. ValueError -> 400, ControlError -> its status, adapter returned False -> 502.

### 16.7 Web UI
- New page `storage.html` + `js/storage.js` ("Storage" in the nav on EVERY page, after Spools): one card per group
  with a tile per slot (colour dot, spool label, grams, moisture badge) and a "Standalone" card; add group (name,
  slot count, protection), add standalone slot, rename, change protection, add a slot to a group, delete (empty only).
  Click a spool tile -> dialog: Move to (select of every slot, occupied ones say "swap with ..."), Load on printer,
  Unplace, Mark dried. An "Unplaced" card lists spools with no place, each with a Move button.
- Spools page: Location column shows `spool.place.label`; row actions Move / Load / Unload; a moisture badge
  (`dry` green, `ok` grey, `needs drying` amber) with title "Estimate". `#spool-<id>` in the URL opens that spool's
  edit dialog.
- Dashboard: the Side card becomes "External" and shows the loaded spool with Unload, or a select + Load button when
  empty. New "Control" card (only when `/api/control/status` answers): live temps (poll every 2 s while the page is
  visible), nozzle/bed target inputs with PLA (210/60), PETG (240/80) and Off buttons, Home All / XY / Z, a jog pad
  (X-/X+/Y-/Y+/Z-/Z+) with a step selector 0.1/1/10/50, one button per macro, chamber temp. While printing, home/jog/
  macro buttons are disabled with the note "Printing - motion locked". Show API errors in the error banner.
- Camera card header: a light toggle button (text "Light on"/"Light off" from `status.light`).
- Presets page: a "Moisture/day" column (blank = material default) editable in the edit dialog.

### 16.8 Camera player (`site/camera.html` + `js/camera.js`)
The go2rtc `stream.html` iframe shows the browser's video controls and a grey spinner whenever the stream stalls.
Config: `camera.go2rtc_base` (e.g. "/rtc") and `camera.stream` (e.g. "k2"). Back-compat: if `go2rtc_url` is set and
matches `<base>/stream.html?src=<name>...`, derive base and stream from it (helper `camera_parts(cfg)` in config.py,
tested). `/api/printer` returns `camera_base` and `camera_stream`; the dashboard iframe loads `camera.html` when
both are set. camera.js (ES module) is SpoolSync's own MSE player for go2rtc's WebSocket API (no go2rtc JS; nothing
is requested when not configured, the browser check has no camera): it opens `<base>/api/ws?src=<stream>`, sends
`{"type":"mse","value":<supported video codecs>}`, adds a SourceBuffer for the `mse` reply and appends every binary
fragment. Timing fix: it holds each one-frame fragment until the next arrives and rewrites its duration (tfhd
default or trun sample duration) to the step between their tfdt times; the K2 feed's frames were shorter than that
step, so Chrome treated each as a discontinuity and kept only keyframes. It keeps the picture live: never plays slower than 1x (speeds up to 1.5x when > 0.4 s behind, not on Safari), jumps to
the newest frame when > 3 s behind (any jump at most once per 2 s; reasons counted in ?debug), steps over holes in the buffered ranges at once, jumps to live when the
playhead is stuck for 3 s while data arrives, and trims video older than 10 s. Reconnect only when no fragment came
for 8 s after it started, 45 s without starting, or the socket closed (after 2 s). `?debug` shows fps/lag/jumps/
reconnects/buffered ranges/readyState. (go2rtc 1.9.x's VideoRTC slowed to 0.1x near the live edge and sat at holes, so the old watchdog
reconnected every 10 s: about 0.1 fps.) Tested by `tests/test_camera_player.py` via `tools/camera_check.js`.
WebRTC first (19 Dec 2026, 16.8b): camera.js plays go2rtc's WebRTC and uses the MSE player above only as the fallback.
Element src = `new URL(base + "/api/ws?src=" + stream, location.href)`
with ws/wss. Not configured -> text "Camera not configured - set it in Settings."

### 16.8b WebRTC player (19 Dec 2026)
Why: Creality Cloud's camera looked smoother. It plays the K2's WebRTC straight into the browser, whose jitter buffer
evens out the feed's late and dropped frames; the MSE player has to retime frames, speed up and skip. camera.js now
sends go2rtc `{"type":"webrtc/offer","value":<sdp>}` on the same `<base>/api/ws?src=<stream>` socket (one recvonly
video transceiver, STUN Cloudflare/Google), gets `webrtc/answer`, both sides trickle `webrtc/candidate` (sdpMid "0"),
and plays the track (jitterBufferTarget 150 ms). Falls back to MSE for the rest of the page when go2rtc sends an
error naming webrtc, the connection fails, no frame shows within 10 s of the answer (go2rtc's port 8555 unreachable,
e.g. away from home) or nothing within 45 s. Started WebRTC that shows no frame for 8 s reconnects (frames counted
with requestVideoFrameCallback; not judged while the tab is hidden). `?mode=mse` / `?mode=webrtc` force one; `?debug`
shows the mode and why WebRTC fell back. Away from home WebRTC needs UDP/TCP 8555 forwarded to CT 102 (go2rtc's
default `webrtc: listen ":8555"`); otherwise it falls back. Tested by `tests/test_camera_player.py` (`--rtc peer /
error / deaf` in `tools/camera_check.js`).

### 16.8a Full-screen camera (`site/live.html` + `js/live.js`)
Dashboard camera card: "⛶ Full screen" link to `/live.html`. The page pins `#cam` to the whole screen and runs
`js/camera.js` in it. On top: ← Dashboard, the job (state badge, name, %, time left, bar; from `/api/printer`),
"Hide spools" (remembered per browser) and "⛶ Full screen" (Fullscreen API; hidden where unsupported). Along the
bottom, over the video: the CFS slots from `/api/slots` grouped per unit ("CFS 1"...), then the external holder if it
has a spool or a toolhead state. Each tile: slot label, a spool disc (colour or multi-colour background, ring = percent
left), colour + material, brand, grams left (amber + "low" when low), and the K2's toolhead state: Loaded (accent
glow), Loading… / Unloading… (amber pulse) from `toolhead_state` / `in_toolhead`. Refreshes on any `/ws` event
(debounced 300 ms) and every 5 s while visible.

### 16.9 Installable web app + Android
- `site/manifest.webmanifest` (name "SpoolSync", start_url "/", display "standalone", background/theme colours from
  style.css, icons 192 and 512 PNG made by `tools/make_icons.py` - stdlib only (zlib + struct), writes
  `site/icons/icon-192.png` / `icon-512.png`, a filled circle on the background colour). Every page:
  `<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">` (the site sits behind a login
  proxy; without use-credentials the manifest request is refused) and registers `/sw.js`.
- `site/sw.js`: network-first for same-origin GETs of html/css/js with a cache fallback; NEVER cache `/api/`, `/ws`,
  `/rtc/` or non-GET requests.
- Android stays the tag tool (no web switching needed to write a tag): keep Inventory, New spool, Spool detail,
  Presets. Spool detail shows `place.label` and the moisture status read-only and gains an "Open in web app" button
  (Intent ACTION_VIEW to `<web url>/spools.html#spool-<id>`). Settings gains "Web app URL" (Prefs key `web_url`,
  default = the server URL). Models: `Spool.place` is optional (`Place? = null`, fields kind/label all defaulted) and
  `moisture_status` optional - decode `real_api/*.json` in tests as before.

## 17. v5 (19 Nov 2026, written by Claude in chat, not ONC) - beats older sections where they differ

### 17.1 Locations, print-from rules and Load (replaces the v4 "Load moves the spool to the printer")
Owner prints straight FROM the S4 dryer, so Load must never move a spool that is already in a place it may
print from. Everything is user-defined on the Storage page; nothing is hard-coded per material.
- Migration 4: `storage_groups.slotless`, `.print_from`, `.materials`, `.required_for`; `storage_slots.print_from`,
  `.materials`, `.required_for` (NULL = inherit the group). Materials are comma lists, compared upper-case.
- **Slotless group** (e.g. "Shelf"): no positions; each spool in it gets a hidden slot row, empty rows are deleted
  (`storage._cleanup_slotless`). Can't be print-from. `move_spool(..., group_id=)` puts a spool in one.
- **Feeding** = `slots` printer 1 `slot_no 0` points at the spool. The spool KEEPS its storage place (moisture keeps
  that place's protection, e.g. drying in the S4). Only one spool feeds at a time. `place_of` adds `feeding`.
- `storage.load_spool(conn, id, target_slot_id=None, displaced=None)` returns `{"status": ...}`:
  `loaded` (stays put if its slot allows its material, else moved to the only allowed slot),
  `choose_target` (several allowed slots -> `options`), `choose_displaced` (target holds a spool -> `occupant`,
  `can_swap`, `places`; answer with `displaced` = `{"mode":"swap"}` / `{"mode":"slot","id"}` / `{"mode":"group","id"}` /
  `{"mode":"unplace"}`). A material listed in any print-from slot's `required_for` may ONLY load there (TPU -> TPU holder).
  No print-from locations defined -> the spool just feeds where it is. `unload_spool` only stops feeding.
- UI: `site/js/places.js` (`SS.loadSpool`, `SS.pickSlot`, `SS.pickPlace`) drives the questions on every page.
  Storage page: Edit dialog (name, protection, Print from here, allowed materials, required-for), slotless groups.

### 17.2 Creality link (port 9999) - `spoolsync/creality_link.py`
Short-lived WebSocket to the K2's own Creality service (what Creality's app and ha_creality_ws use). On with the
moonraker adapter (`printer.creality_link: auto`, `printer.creality_port: 9999`). Load writes the spool's filament to the
external holder with `{"method":"set","params":{"modifyMaterial":{boxId,id,type,name,vendor,color "#0RRGGBB",minTemp,maxTemp}}}`
(never `rfid`; skipped while printing) and reads boxsInfo back to confirm -> the load response has `printer: {ok,...}`.
`/api/printer` has `external` = what the printer says is on the external holder. Tests use an injected fake connect -
never the network. NOT built yet (needs a capture of a real load/unload, owner runs it 20 Nov): detecting the printer's
own Load/Unload to show "Ready to load" -> "Loaded" and auto-unfeed.

### 17.3 Heater auto-off - `control.HeaterGuard`
`POST /api/control/temp` with target > 0 arms it; the watcher poll turns both heaters off (`M104 S0\nM140 S0`) after
`control.heater_timeout_min` (30) if no print started; a print starting disarms it. `/api/control/status` has
`heater_auto_off: {auto_off_at, message}`, shown on the Control card.

### 17.4 Update button - `spoolsync/updater.py`, Settings > Updates
`GET /api/system/version`, `POST /api/system/check|update|rollback`. Fast-forward only from origin/<current branch>,
refuses if tracked files were edited by hand or while printing, pip install -r requirements.txt, then restarts
(`systemd-run ... systemctl restart spoolsync` under systemd, else exit 75). Remembers the previous commit in
`.git/spoolsync-previous` for one Roll back. Background check every 6 h; nav shows a dot on Settings when updates wait.
`updates.enabled: auto` = on unless the fake adapter is used (so tests and the demo never run git).
- 17.5 Place chooser (`SS.placeSelect` in places.js): every "where does this spool go" field is two dropdowns -
  Location (Unplaced / groups / standalone slots), then Slot only for a group with slots. Used by the Storage spool
  dialog, Spools page Add / Edit / Move. The old free-text `location` field is gone from the UI (column kept).
- 17.6 Camera (fixes 16.8): go2rtc's `video-stream.js` exports nothing (it only registers `<video-stream>`), so
  `import {VideoStream}` was undefined and the player never started. camera.js now imports `{VideoRTC}` from
  `<base>/video-rtc.js` (exported) and extends it: mode mse, controls off, no demo overlay. Don't seek to the live
  edge - VideoRTC already does it with playbackRate. Watchdog only reconnects after a started stream stalls 10 s, or
  if nothing starts within 45 s (the K2's WebRTC handshake takes several seconds). Tested with go2rtc 1.9.15 and a
  delayed exec source, incl. killing the source mid-stream.

### 17.7 Printer Load / Unload detection - `spoolsync/feed.py` (20 Nov 2026, from a real capture)
Creality link `feedState`: unload 11 -> 12 -> 13 -> 14 -> 0 (~22 s); load 1 -> 2 (feed + purge) -> 3 -> 0 (~77 s).
A load that didn't take went 2 -> 3 -> 0 in 1.4 s, so a load counts only after >= 10 s in state 2 (`MIN_FEED_S`).
`FeedStateMachine` (pure) -> events; `FeedTracker` (polled every 2 s in the app lifespan, own db connection):
- With the link on, Load in SpoolSync does the moves/questions but does NOT mark feeding: it sets a pending
  "Ready to load" (15 min) and writes the printer's filament. The printer's own successful load then marks it
  feeding and, if the printer's external filament differs from the spool, writes ours back.
- A printer Unload un-feeds the feeding spool (not the pending one).
- A printer load with nothing pending, or the external filament changed on the printer's screen (not by us -
  our writes are ignored for 30 s), is matched to stored spools (same material family via creality_type,
  colour within RGB distance 60): one match -> fed automatically, with Undo; otherwise `ask` with suggestions.
- `GET /api/feed`, `DELETE /api/feed/pending`, `DELETE /api/feed/ask`, `POST /api/feed/undo`;
  Load body `loaded_on_printer: true` = it's already on the printer, feed now. Dashboard External card shows it.
- `boxsInfo.colorMatch` ([{id: "T1A", boxId, materialId}, ...] = G-code filament -> box/slot) is saved into the
  running print's `prints.box_meta.color_match` - the data needed to replace the SPEC 11 slot guess once a CFS exists.

## 18. v6 polish (23 Nov 2026, Claude in chat) - beats older sections where they differ

### 18.1 Spools
- Finish per spool: `spools.finish` (migration 6) - one of "", matte, silk, transparent, glow, marble,
  sparkle, metallic, wood, carbon, rainbow. Empty = guessed from the preset name + colour name
  (`inventory.guess_finish`, "Generic PLA Matt" -> matte). API returns `finish` + `finish_custom`.
- `POST /api/spools/{id}/clone` (optional `{slot_id|group_id}`) -> new full spool, same preset, colour,
  colour name, finish, notes, low threshold and remembered empty-spool weight.
- `DELETE /api/spools/{id}?permanent=1` deletes for good (usage rows, CFS/storage placement too).
  Plain DELETE still archives. `PATCH {archived: 0}` restores.
- Page: "In stock" summary groups non-archived spools by material + finish + colour name (click = filter);
  table columns chip | Type | Brand | Remaining | Location; colour name only on the chip's hover;
  chip = rounded square with finish overlay + moisture dot (green dry / grey ok / orange needs drying);
  one Load/Unload button that flips; weigh lives in Edit; Add takes "How many".

### 18.2 Presets
- `PATCH /api/presets/{id}` edits any column (CFS code format still checked; blank code = unchanged).
- `DELETE /api/presets/{id}` -> 204, 409 while spools use it. `GET /api/presets` adds `spool_count`.
- `create_preset` defaults net 1000 g / empty spool 200 g and requires name, brand, material (was a 500).

### 18.3 Dashboard
- Top: job card (thumbnail, file name without folders, folder, progress bar, printing-for, time left,
  done-at, filament). `/api/printer` adds `job` {name, folder, path, progress, print_duration,
  time_left (from progress, only after 2 % and 60 s), filament_used_m}. Snapshot gains
  `print_duration` and `filament_used_mm` from print_stats.
- Camera + Control under it, Filament below. Camera iframe is only rebuilt when its URL changes.
  Control is built once and updated in place (typing a target isn't wiped by the 2 s poll); nozzle/bed
  targets have Set buttons (they were never sent before).

### 18.4 Files tab (`files.html`, `spoolsync/files.py`)
- `MoonrakerFiles` (real printer) / `LocalFiles` (fake adapter, `data/gcodes`). Paths are relative to
  the gcodes root; `..`, `.`, `~` refused.
- API: `GET /api/files?path=` {dirs, files[name,size,modified,estimated_time,filament_weight,
  has_thumbnail], kind, printing}; `GET /api/files/thumb|meta|download?path=`; `POST /api/files/upload`
  (multipart, many `file` + `path`); `POST /api/files/folder {path}`; `POST /api/files/move {source,dest}`
  (rename = move); `DELETE /api/files?path=&dir=1` (409 for the printing file); `POST /api/files/print
  {path}` (409 while printing).
- UI: breadcrumbs, upload button + drop files anywhere (progress bars), drag a row onto a folder or a
  breadcrumb to move, Rename/move dialog with folder browser, download, delete, Print with confirm.

### 18.5 Filament database lookup (24 Nov)
- `spoolsync/catalog.py` + bundled `catalog_data/spoolmandb.json.gz` (SpoolmanDB, MIT, 1.75 mm only,
  ~6.7k colour entries, 74 KB). `POST /api/catalog/refresh` rebuilds it from the GitHub source tarball
  into the data folder (falls back to the bundled copy).
- `GET /api/catalog/search?q=&brand=&material=` (all words must match brand/line/material/colour);
  `GET /api/catalog/status`; `POST /api/catalog/{id}/preset` returns the preset with the same name or
  creates one (brand, material, weights, empty spool, temps, density; CFS code copied from a preset of
  the same material, unverified).
- UI: "Look up" box at the top of Add spool (fills type, colour, colour name, finish, grams) and of
  Add preset; Presets page shows the database size + Update button.
- Storage rules match material families: "TPU" covers "TPU-95A", "PETG" covers "PETG-CF"; "PLA" does
  not cover "PLA+".

### 18.6 Colour list per filament (24 Nov)
- `presets.catalog_key` ("Brand|Line|Material", migration 7) links a preset to a SpoolmanDB product
  line. Set when a preset is made from the database or linked on the Presets page; guessed and saved
  on first use when the preset name clearly means one line ("Sunlu Matte Rapid PETG" -> Sunlu High
  Speed Matte PETG, "rapid" = "high speed").
- `preset_colours` table: the user's own colours per preset. `GET /api/presets/{id}/colours` ->
  {colours (database, sorted), user, line, catalog_key}; `POST` {name, hex, finish} (same name =
  update); `DELETE /api/presets/{id}/colours/{cid}`. `GET /api/catalog/lines?q=` for linking.
- UI: Add/Edit spool colour = grid of every colour of the type (user colours tagged "user") +
  "Not listed" (colour, name, finish, "save to the filament" ticked by default). Preset dialog search
  lists whole product lines; picking one fills an empty form or just links when editing.

### 18.7 OrcaSlicer integration (24 Nov)
- `spoolsync/orca.py`: Orca user filament presets - "SpoolSync - Loaded spool" (feeding spool) + one per
  stock group (preset + colour + finish). Each inherits an Orca built-in K2 profile (`BASES`, auto by
  material/finish, or the preset's `orca.inherits`), `compatible_printers: []`, overrides type, vendor,
  colour, density, diameter, spool weight, nozzle/bed (all plates + first layer) and preset tuning.
- Preset tuning `presets.orca` (JSON, migration 8): inherits, first_layer_nozzle, first_layer_bed,
  flow_ratio, pressure_advance (+enable), max_volumetric_speed, fan_min, fan_max, retraction_length,
  retraction_speed, cost_per_kg. Edited in the preset dialog ("Orca settings").
- API: `GET /api/orca/profiles` {version, profiles[file, name, json, info]}, `/api/orca/profiles.zip`,
  `/api/orca/bases`, `/api/orca/setup` (LAN URL, token set?). `/orca-tools/install.ps1|spoolsync-orca-sync.py|
  spoolsync-check.py` outside /api (no token); install.ps1 gets this server's address filled in.
- PC: `irm http://192.168.178.54:8000/orca-tools/install.ps1 | iex` -> %LOCALAPPDATA%\SpoolSync, Startup
  shortcut running `pythonw spoolsync-orca-sync.py --server ...` (every 30 s, writes/removes only
  "SpoolSync - *" files in %APPDATA%\OrcaSlicer\user\*\filament; Orca sees changes on restart), copies the
  post-processing line to the clipboard. Log %LOCALAPPDATA%\SpoolSync\orca-sync.log.
- Export check (orca/spoolsync-check.py, rewritten - it used to POST to the server root): sends grams,
  types, colours, filament names to `/api/check`; server answers `warnings` (not enough filament; wrong
  material family - PLA+ counts as PLA; colour > RGB 90 away). Windows Yes/No box "Continue anyway?";
  unreachable server never blocks.
- Dashboard: job card shows a warning when the running print's G-code material/colour doesn't match the
  loaded spool (`job.warning`).

### 18.8 Automatic CFS material codes (24 Nov)
- The tag's 6-char material code = "1" + Creality's `filament_id`, a key into the printer's built-in
  material list (unknown codes can't work, so codes are never invented). Real list taken from Creality
  Print's K2 profiles (`spoolsync/cfs_codes.py`): 00001 Generic PLA, 00002 PLA-Silk, 00003 PETG, 00004 ABS,
  00005 TPU, 00006 PLA-CF, 00007 ASA, 00008 PA, 00014 PETG-CF, 00016 PAHT-CF, 00020 PET, ... and
  Creality's own (01001 Hyper PLA, 06002 Hyper PETG - both confirmed on the K2, 04001 CR-PLA, ...).
- A preset with blank codes = Automatic: closest generic code from the material family (+ silk), vendor
  0000; Creality-brand presets named like a Creality product get that product's code + vendor 0276.
  `effective()` is used for tag writing (`tagcodec.payload_for_spool`) and CFS slot matching.
- Presets API adds `cfs` {material_code, vendor_code, name, auto}. Blank codes are allowed (= Automatic).
- Migration 9: unverified codes -> blank (old seeded TPU 100008 and ASA 100005 were wrong); seeding stores
  only the two confirmed codes. Catalog-made presets no longer copy another preset's code.
- Brand and exact colour don't need a code: the colour is its own tag field and the serial is SpoolSync's
  spool number.

- 18.7 addendum (24 Nov): fixed-name "follow" profiles always exist - "SpoolSync - Loaded spool" (external
  holder) and "SpoolSync - CFS 1A".."1D" for every connected CFS unit (unit counted when any of its slots
  is present or assigned) - holding the current spool's settings, or a grey "(empty)" PLA placeholder, so
  they can be set once as a project's filaments in Orca and never vanish.

### 18.9 Orca "Load AMS" from SpoolSync (24 Nov)
- Orca 2.3.2+ filament sync: for Creality printers `CrealityPrintAgent` tries the printer's own port
  9999 at the print host's IP (= SpoolSync, so it fails) and falls back to `MoonrakerPrinterAgent`, which
  first reads Moonraker's `lane_data` database namespace (`GET /server/database/item?namespace=lane_data`;
  per lane: lane (0-based string), material, color, filament_id, nozzle_temp, bed_temp). The Orca proxy now
  answers that from SpoolSync (`orca.lane_data`): CFS connected -> lane n-1 per slot of every unit; no CFS
  -> lane 0 = feeding spool. Other namespaces still go to the printer.
- A lane's filament_id only matches *root* presets, so SpoolSync profiles are now standalone: the K2
  generic base (inherits chain resolved from Orca's profiles, bundled in `orca_data/k2_bases.json`) + our
  overrides, `inherits: ""`, own `filament_id` = "P" + md5(profile name)[:7] (Orca's user-filament form),
  .info base_id empty. Lanes point at the stock-group profile of the spool in that slot.

## 19. 3D G-code preview (30 Nov 2026, Claude in chat) - beats older sections where they differ
- `site/preview.html` (full screen, no nav bar, like live.html) + `js/preview.js`. No libraries: `js/gcode_parse.js`
  turns raw gcode bytes into extrusion segments (x0 y0 z0 x1 y1 z1, tool, `;TYPE:` feature, byte offset of the line),
  layers (`;LAYER_CHANGE` / `;LAYER:`, else from Z), colours/types from `; filament_colour` / `; filament_type`, bed
  from `; printable_area`. G0/G1/G2/G3 (I/J or R), G90/G91, M82/M83, G92, T<n>. Runs in `js/gcode_worker.js`.
  `js/gcode_view.js` draws every segment as an instanced, camera-facing, bead-shaded quad (WebGL2), over a bed grid.
- `?path=<file>[&v=modified-size]`: Files tab "3D" button (plain gcode only). Layer + "Moves" sliders scrub through
  the print; colour by Filament (file's colours per T<n>) or Feature; views ⟲ / Top / Front; drag turns, right-drag
  or two fingers move, wheel or pinch zooms.
- `?live=1`: Dashboard job card "3D view" and the camera page's "3D" button. Follows the current print from
  `/api/printer` every 3 s: segments before `job.file_position` (Klipper `virtual_sdcard.file_position`; else
  progress × size) solid, the rest a faint ghost, a white marker at the nozzle. Moving a slider stops following until
  "Follow the print".
- `GET /api/files/gcode?path=&v=`: the whole file, gzipped when accepted (level 1), `X-Gcode-Size` = real size,
  cached a week when `v` is given. `job` in `/api/printer` adds `file_position`, `file_size`, `current_layer`,
  `total_layer` (print_stats.info).
- Demo mode writes `demo_two_colour_box.gcode` (two colours, arcs, thumbnail) into the local gcodes folder.
- 19a Skip a part (30 Nov): Orca "Label objects" + "Exclude objects" write `EXCLUDE_OBJECT_DEFINE/_START/_END`;
  the parser gives each segment its part (`attr` is now 4 bytes: tool, feature, part, 0; `objects[]` with name,
  center, polygon, box). "Parts (n)" in the 3D view lists them; tapping a part in 3D selects it (ray vs part box).
  Live, during a print: `GET /api/print/objects` (Klipper `exclude_object`: supported, state, objects
  [name, excluded, current]) and per part "Skip" -> confirm dialog -> `POST /api/print/exclude {name}` ->
  `EXCLUDE_OBJECT NAME=<printer's name>`. Server refuses: no running print (409), unknown part (404), names with
  spaces or odd characters (400), the last part left (409, cancel instead); an already skipped part sends nothing.
  Skipped parts show red. Firmware without `exclude_object` -> "supported": false with a reason.
- 19b Hologram toggle (1 Dec): "Hologram" button in the 3D view shows/hides the see-through rest of the print above
  the current point (live: what's still to print; file: above the sliders). Remembered per browser, separately for
  live (default on) and file previews (default off).
- 19c Model only (1 Dec): "Model only" button hides what isn't the model: segments whose `;TYPE:` matches
  skirt/brim/prime/tower/wipe/purge/support/custom, moves before the first `;TYPE:` (start gcode, purge line), and,
  when the file labels its parts, anything outside a part. Done in the vertex shader (no re-upload); the nozzle
  marker and bed stay. Remembered per browser. The top bar wraps on phones; legend and Parts sit below it.

## 20. One place per spool (3 Dec 2026, Claude in chat) - beats older sections where they differ
- A CFS slot (1-16) is a place like a storage slot; a spool is in one place only. Putting a spool in a CFS slot
  (watcher reads its tag, `PUT /api/slots/{n}`, drag on Storage, `POST /api/spools/{id}/move {cfs_slot}`) takes it
  out of its storage slot, other CFS slots and the side holder. The spool it replaces swaps into the place the new
  one came from (storage slot or CFS slot); with nowhere to go it is unplaced and remembered in
  `slots.left_spool_id`, so the next spool put in that slot (by hand or seen by the printer) still swaps - unless
  it was put away meanwhile. Moving a CFS spool onto a taken storage slot puts that slot's spool in the CFS slot.
- `/api/storage` has `cfs` (slots the printer reported: slot_no, label, spool); the place pickers list "CFS" as a
  location with a slot dropdown. Bulk move to a CFS slot takes one spool.
- Watcher: an untagged slot that stays present and now shows the picked spool's colour (SpoolSync's CFS sync wrote
  it) keeps the picked spool instead of re-matching (a non-unique match used to clear it).
- Startup (`db.connect`) repairs a spool listed in two places: the CFS wins, two CFS slots keep the newest.

## 21. Print costs (3 Dec 2026, Claude in chat)

- `spoolsync/costs.py`. Price per kg for a spool: its colour's Orca "Cost per kg" (Presets > colour), else
  the preset's, else `spools.default_cost_per_kg` (Settings; 0 = none). Worked out when asked, so a new
  price re-prices old prints too. No price = cost unknown, never 0.
- `/api/prints`: each usage entry gets `cost`, each print `cost` + `cost_complete`.
  `/api/costs/monthly?months=12`: `{currency, months: [{month, grams, cost, unpriced_g, prints}]}`, newest
  first, by when usage was charged (UTC), weigh-in corrections included.
- History: Spending card (this month, last 12 months, a bar per month) and a Cost column.
  Settings > Spools: currency symbol (`spools.currency`, default £) and default cost per kg.

## 22. Phone app = web app + NFC (3 Dec 2026, Claude in chat) - replaces the native screens of 14.4 / 16.9

- The Android app shows the web UI in a WebView (`ui/WebAppScreen.kt`; URL = app setting "Web app URL", else the
  server URL; first run or no connection shows the connect screen; the Settings QR link still connects it).
  The old native Inventory / Set up / Presets / Spool / New spool screens are gone.
- Native parts: Write (two tags per spool, verify, link UID), Scan (+ Inspect for unknown tags) and the app's
  connection settings, shown full-screen over the page. Holding a tag to the phone at any time shows
  "Tag: #id name - Open" (or "Unknown tag - Inspect") at the bottom; it never navigates on its own.
- Bridge `window.SpoolSyncApp` (`AppBridge.kt`): `writeTag(id)`, `scanTag()`, `openSettings()`, `hasNfc()`,
  `version()`. The web side wraps it as `SS.app` (null in a browser). After a write the app fires
  `spoolsync-tag-written` on the page. The app hands the page its token (localStorage `spoolsync_token`).
- Web UI in the app: nav gets "Scan tag" and "App"; spool rows get "Write tag" / "Tag ✓"; the spool dialog shows
  the tag state with "Write NFC tags"; adding one spool opens the write screen straight away.
- Back: closes the NFC screen, then an open page dialog, then goes back a page, then leaves the app.
  File inputs use the system picker; downloads open in the browser; other sites open in the browser.

## 23. Phone notifications (3 Dec 2026, Claude in chat)

- `spoolsync/notify.py` `Notifier`: on the EventBus (`print_finished` → print_done / print_failed / print_cancelled
  with time taken, grams and cost; `spool_low`) plus `tick(snap, toolhead)` from the watcher loop (printing →
  paused; CFS loading/unloading/changing longer than `notify.swap_stuck_min`, once per swap). Kept in memory
  (last 100), each `{id, at, kind, title, body, url}`; `boot` changes when the server restarts.
- `GET /api/notifications?after=<id>&boot=<boot>&wait=<s≤50>` long-polls; `after=-1` = just the cursor; another
  boot = empty list + new cursor (no replay). `POST /api/notifications/test`. Config section `notify` (each kind
  on/off, cancelled off by default), edited on Settings > Phone notifications (saves at once).
- The phone app polls it from a foreground service and shows Android notifications (tap opens the `url` page).

## 24. Camera on the LAN address (3 Dec 2026, Claude in chat)

- `spoolsync/rtc_proxy.py`: SpoolSync answers `/rtc/*` itself (WebSocket + GET) by forwarding to go2rtc at
  `camera.go2rtc_local` (default `http://127.0.0.1:1984`, same CT; go2rtc lets localhost in without its
  password). Only when `camera.go2rtc_url` is a `/rtc/...` path. Before this `/rtc` existed only behind Caddy on
  spool.branchlab, so the camera was blank on `http://192.168.178.54:8000` (the phone app's address).

## 25. Gcode folder: moves and deletes (2 Jan 2027, Claude in chat)

- The PC helper's gcode folder sync also removes files on the printer/SpoolSync that were moved, renamed or
  deleted in the PC folder (Jake, 2 Jan; it was upload-only before). Move = upload to the new place, then delete
  the old copy. Folders gone from the PC are removed once empty.
- Only files in the helper's state (sent from this PC, or found there identical) are candidates, and only if the
  printer's copy still has the same size. Seen missing in two loops, or at once on Pull now. Skipped when the PC
  folder is missing or part of it can't be read, and while the printer is off. A printing file is retried later.
- Held back, never deleted on its own: everything gone when the PC folder is empty, more than 5 files that are
  also more than are left, and files already gone when this version first ran. Pull now returns them as `gone`
  and the Files tab asks. Changing the folder setting starts with a fresh state.
