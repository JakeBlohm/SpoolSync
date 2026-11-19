import os
import re
import struct
import zlib

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _normalize_rgb(value):
    return tuple(int(channel) for channel in value[:3])


def _parse_color(value):
    if value is None:
        return None

    value = value.strip().lower()
    if value.startswith("var("):
        return None

    match = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", value)
    if match:
        hex_value = match.group(1)
        if len(hex_value) == 3:
            hex_value = "".join(char * 2 for char in hex_value)
        return (
            int(hex_value[0:2], 16),
            int(hex_value[2:4], 16),
            int(hex_value[4:6], 16),
        )

    match = re.fullmatch(
        r"rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)",
        value,
    )
    if match:
        return tuple(int(part) for part in match.groups())

    match = re.fullmatch(
        r"rgba\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(?:,\s*[\d.]+\s*)?\)",
        value,
    )
    if match:
        return tuple(int(part) for part in match.groups())

    return None


def _css_body_background(css_text):
    root_vars = {}
    for block in re.finditer(r":root\s*\{([^}]*)\}", css_text, re.S):
        for name, value in re.findall(
            r"(--[A-Za-z0-9_-]+)\s*:\s*([^;]+);",
            block.group(1),
        ):
            root_vars[name] = value.strip()

    body_match = re.search(r"(?<![\w-])body\s*\{([^}]*)\}", css_text, re.S)
    if not body_match:
        return None

    body_block = body_match.group(1)
    prop_match = re.search(r"background-color\s*:\s*([^;]+);", body_block, re.S)
    if not prop_match:
        prop_match = re.search(r"(?<![\w-])background\s*:\s*([^;]+);", body_block, re.S)
    if not prop_match:
        return None

    value = prop_match.group(1).strip()
    var_match = re.fullmatch(
        r"var\(\s*(--[A-Za-z0-9_-]+)\s*(?:,\s*([^)]+))?\)",
        value,
    )
    if var_match:
        var_name = var_match.group(1)
        fallback = var_match.group(2)
        if var_name in root_vars:
            value = root_vars[var_name].strip()
        elif fallback is not None:
            value = fallback.strip()

    return _parse_color(value)


def _chunk(chunk_type, data):
    return (
        struct.pack(">I", len(data))
        + chunk_type
        + data
        + struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
    )


def make_icon(size: int, bg_rgb: tuple, fg_rgb: tuple, out_path: str):
    if size <= 0:
        raise ValueError("size must be positive")

    bg = _normalize_rgb(bg_rgb)
    fg = _normalize_rgb(fg_rgb)
    radius = max(0, size // 2 - 2)
    radius2 = radius * radius
    center = (size - 1) / 2.0

    raw_rows = []
    for y in range(size):
        row = bytearray([0])
        dy = y - center
        dy2 = dy * dy
        for x in range(size):
            dx = x - center
            if dx * dx + dy2 <= radius2:
                row.extend(fg)
            else:
                row.extend(bg)
        raw_rows.append(bytes(row))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"".join(raw_rows))
    png = (
        _PNG_SIGNATURE
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )

    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    with open(out_path, "wb") as handle:
        handle.write(png)


def _main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    css_path = os.path.join(root, "site", "css", "style.css")

    bg = (20, 22, 26)
    if os.path.exists(css_path):
        with open(css_path, "r", encoding="utf-8") as handle:
            css_text = handle.read()
        parsed_bg = _css_body_background(css_text)
        if parsed_bg is not None:
            bg = parsed_bg

    icons_dir = os.path.join(root, "site", "icons")
    os.makedirs(icons_dir, exist_ok=True)

    make_icon(192, bg, (255, 255, 255), os.path.join(icons_dir, "icon-192.png"))
    make_icon(512, bg, (255, 255, 255), os.path.join(icons_dir, "icon-512.png"))


if __name__ == "__main__":
    _main()
