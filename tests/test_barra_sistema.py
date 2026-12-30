"""Barras del teléfono: acompañan al mapa y a cada pantalla, en claro y en oscuro."""

import json
import re
from pathlib import Path

from tests.test_mcp_frontend import correr_en_node

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
MODULO = FRONTEND / "src" / "lib" / "barraSistema.ts"


def _color(ruta: str, tema: str) -> object:
    return correr_en_node(MODULO, "m.colorDeBarra(...arg)", [ruta, tema])


def test_en_el_mapa_la_barra_es_blanca_o_el_fondo_del_mapa_oscuro():
    paleta = (FRONTEND / "src" / "lib" / "paletaOscura.ts").read_text(encoding="utf-8")
    fondo = re.search(r"fondo: '(#[0-9a-f]{6})'", paleta)
    assert fondo is not None
    assert _color("/map", "dark") == fondo.group(1)

    claro = _color("/map", "light")
    assert claro == "#ffffff"
    manifiesto = json.loads((ROOT / "source/static/manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifiesto["theme_color"] == claro
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert f'<meta name="theme-color" content="{claro}"' in html


def test_las_secciones_usan_el_comienzo_de_su_fondo():
    for hoja, tema in (("mobile.css", "light"), ("dark.css", "dark")):
        css = (FRONTEND / "src" / "styles" / hoja).read_text(encoding="utf-8")
        fondo = re.search(r"--m-wash: linear-gradient\(180deg, (#[0-9a-f]{6})", css)
        assert fondo is not None
        for ruta in ("/fleet", "/viajes", "/geocercas", "/reportes", "/ajustes"):
            assert _color(ruta, tema) == fondo.group(1)


def test_el_acceso_usa_el_fondo_del_login():
    css = (FRONTEND / "src" / "styles" / "login.css").read_text(encoding="utf-8")
    claro, oscuro = re.findall(r"--canvas: (#[0-9a-f]{6})", css)
    assert _color("/", "light") == claro
    assert _color("/", "dark") == oscuro


def test_el_degradado_del_mapa_usa_el_color_de_la_barra_y_solo_en_la_app_instalada():
    estilos = FRONTEND / "src" / "styles"
    movil = (estilos / "mobile.css").read_text(encoding="utf-8")
    for css, tema in ((movil, "light"), ((estilos / "dark.css").read_text(encoding="utf-8"), "dark")):
        assert re.findall(r"--m-barra: (#[0-9a-f]{6})", css) == [_color("/map", tema)]
    antes = movil.split(".m-screen--map::before")
    assert len(antes) == 2
    assert antes[0].rstrip().endswith("@media (display-mode: standalone) {")
