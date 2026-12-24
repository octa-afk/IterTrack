"""PWA instalable: manifiesto, íconos y metas en el shell."""

import re
import struct
import zlib
from pathlib import Path

import pytest

from source.main import app

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "frontend" / "index.html"
DIST = ROOT / "frontend" / "dist"
requires_build = pytest.mark.skipif(
    not (DIST / "index.html").is_file(),
    reason="frontend build missing; run: npm --prefix frontend run build",
)


def png_size(body: bytes) -> tuple[int, int]:
    assert body[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", body[16:24])


def png_rgb_rows(body: bytes) -> tuple[int, int, list[bytes]]:
    """Decodifica un PNG RGBA de filtro 0 (los íconos se generan así)."""
    pos = 8
    idat = bytearray()
    width = height = 0
    while pos < len(body):
        length = struct.unpack(">I", body[pos:pos + 4])[0]
        tag = body[pos + 4:pos + 8]
        data = body[pos + 8:pos + 8 + length]
        pos += 12 + length
        if tag == b"IHDR":
            width, height = struct.unpack(">II", data[:8])
        elif tag == b"IDAT":
            idat.extend(data)
    raw = zlib.decompress(bytes(idat))
    stride = width * 4 + 1
    rows = [raw[y * stride:(y + 1) * stride] for y in range(height)]
    assert all(row[0] == 0 for row in rows)
    return width, height, [row[1:] for row in rows]


def test_manifest_serves_installable_pwa(client):
    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/manifest+json"
    manifest = response.json()
    assert manifest["name"] == "IterTrack"
    assert manifest["short_name"] == "IterTrack"
    assert manifest["lang"] == "es"
    assert manifest["id"] == "/map"
    assert manifest["start_url"] == "/map"
    assert manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    assert re.fullmatch(r"#[0-9a-fA-F]{6}", manifest["theme_color"])
    assert re.fullmatch(r"#[0-9a-fA-F]{6}", manifest["background_color"])
    icons = {(icon["sizes"], icon["purpose"]): icon["src"] for icon in manifest["icons"]}
    assert icons[("192x192", "any")] == "/icons/icon-192.png"
    assert icons[("512x512", "any")] == "/icons/icon-512.png"
    assert icons[("512x512", "maskable")] == "/icons/icon-maskable-512.png"


@pytest.mark.parametrize(
    ("path", "size"),
    [
        ("/icons/icon-192.png", 192),
        ("/icons/icon-512.png", 512),
        ("/icons/icon-maskable-512.png", 512),
        ("/apple-touch-icon.png", 180),
    ],
)
def test_pwa_icons_are_served_as_png(client, path, size):
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert png_size(response.content) == (size, size)


def test_maskable_icon_keeps_its_art_inside_the_safe_zone(client):
    response = client.get("/icons/icon-maskable-512.png")
    assert response.status_code == 200
    width, height, rows = png_rgb_rows(response.content)
    assert (width, height) == (512, 512)
    background = (0x1B, 0x3A, 0x99)
    cx = cy = 256.0
    safe_radius = 0.4 * 512  # 204.8 px: el 80% central que ninguna máscara recorta
    art_pixels = 0
    for y in range(height):
        row = rows[y]
        for x in range(width):
            pixel = tuple(row[x * 4:x * 4 + 3])
            if pixel != background:
                art_pixels += 1
                if (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 > safe_radius ** 2:
                    pytest.fail(f"pixel de arte fuera de la zona segura en ({x}, {y})")
    assert art_pixels > 0


def test_unknown_icon_returns_404(client):
    assert client.get("/icons/does-not-exist.png").status_code == 404


def test_pwa_routes_are_hidden_from_openapi():
    paths = app.openapi()["paths"]
    assert "/manifest.webmanifest" not in paths
    assert "/apple-touch-icon.png" not in paths
    assert "/icons/{filename}" not in paths


def test_index_html_declares_pwa_and_ios_metas():
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert re.search(r'<link rel="manifest" href="/manifest\.webmanifest"', html)
    assert re.search(r'<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon\.png"', html)
    assert re.search(r'<meta name="theme-color" content="#[0-9a-fA-F]{6}"', html)
    assert 'name="apple-mobile-web-app-capable" content="yes"' in html
    assert 'name="apple-mobile-web-app-status-bar-style" content="black-translucent"' in html
    assert 'name="apple-mobile-web-app-title" content="IterTrack"' in html


@requires_build
def test_built_shell_links_the_manifest(client):
    html = client.get("/map").text
    assert "/manifest.webmanifest" in html
    assert "/apple-touch-icon.png" in html
