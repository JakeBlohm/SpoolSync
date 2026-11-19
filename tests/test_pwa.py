import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_make_icons():
    try:
        from tools import make_icons

        return make_icons
    except Exception:
        module_path = ROOT / "tools" / "make_icons.py"
        spec = importlib.util.spec_from_file_location("tools.make_icons", module_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


def _has_png_signature(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            return handle.read(8) == b"\x89PNG\r\n\x1a\n"
    except OSError:
        return False


def _ensure_site_icons() -> None:
    icon_192 = ROOT / "site" / "icons" / "icon-192.png"
    icon_512 = ROOT / "site" / "icons" / "icon-512.png"
    if _has_png_signature(icon_192) and _has_png_signature(icon_512):
        return
    _load_make_icons()._main()


@pytest.fixture(autouse=True)
def _pwa_site_icons():
    _ensure_site_icons()
    yield


def test_manifest_200(client):
    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200


def test_sw_200(client):
    response = client.get("/sw.js")
    assert response.status_code == 200


def test_manifest_fields(client):
    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200

    manifest = json.loads(response.text)
    assert manifest["name"] == "SpoolSync"
    assert manifest["start_url"] == "/"
    assert manifest["display"] == "standalone"

    icons = manifest.get("icons", [])
    sizes = {icon.get("sizes") for icon in icons}
    assert {"192x192", "512x512"} <= sizes

    site_dir = ROOT / "site"
    for icon in icons:
        icon_path = site_dir / icon["src"].lstrip("/")
        assert icon_path.exists(), f"missing icon file: {icon_path}"


def test_sw_excludes_api(client):
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert "/api/" in response.text


def test_pages_have_manifest():
    site_dir = ROOT / "site"
    html_files = [
        path
        for path in site_dir.glob("*.html")
        if path.name != "camera.html"
    ]
    assert html_files

    for path in html_files:
        content = path.read_text(encoding="utf-8")
        assert 'rel="manifest"' in content, f"missing manifest link in {path}"


def test_icon_png_signature(tmp_path):
    make_icons = _load_make_icons()
    out_path = tmp_path / "test.png"

    make_icons.make_icon(192, (0, 0, 0), (255, 255, 255), str(out_path))

    data = out_path.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
