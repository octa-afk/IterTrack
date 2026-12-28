"""SPA del MCP remoto: la pantalla de permiso y sus dos barreras de redirección.

El frontend no tiene corredor de pruebas propio: `frontend/src/lib/redireccion.ts`
no importa nada y Node lo ejecuta directo (quita los tipos desde la 22.18).
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MODULO = ROOT / "frontend" / "src" / "lib" / "redireccion.ts"
DIST = ROOT / "frontend" / "dist"
requires_build = pytest.mark.skipif(
    not (DIST / "index.html").is_file(),
    reason="frontend build missing; run: npm --prefix frontend run build",
)


def correr_en_node(modulo: Path, expresion: str, argumento: object) -> object:
    """Evalúa `expresion` (usa `m` y `arg`) contra un módulo sin dependencias, en Node."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node no está instalado")
    script = (
        f"const m = await import({json.dumps(modulo.as_uri())});"
        "const arg = JSON.parse(process.argv[1]);"
        f"console.log(JSON.stringify({expresion}));"
    )
    proceso = subprocess.run(
        [node, "--input-type=module", "-e", script, json.dumps(argumento)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if "ERR_UNKNOWN_FILE_EXTENSION" in proceso.stderr:
        pytest.skip("esta versión de Node no ejecuta TypeScript")
    assert proceso.returncode == 0, proceso.stderr
    return json.loads(proceso.stdout)


def _correr(expresion: str, argumento: object) -> object:
    return correr_en_node(MODULO, expresion, argumento)


def test_volver_solo_admite_la_pantalla_de_autorizacion():
    validas = ["/autorizar?solicitud=abc.def.ghi", "/autorizar?solicitud=a%2Fb"]
    invalidas = [
        "",
        None,
        "/autorizar",
        "/map",
        "/autorizarx?solicitud=a",
        "/Autorizar?solicitud=a",
        " /autorizar?solicitud=a",
        "//evil.example/autorizar?solicitud=a",
        "\\\\evil.example",
        "/\\evil.example",
        "/autorizar?solicitud=a\\b",
        "/autorizar?solicitud=a\nb",
        "https://evil.example/autorizar?solicitud=a",
        "javascript:alert(1)",
    ]
    resultado = _correr("arg.map((v) => m.rutaDeVuelta(v))", validas + invalidas)
    assert resultado == validas + [None] * len(invalidas)


def test_el_login_retoma_la_solicitud_codificada():
    ruta = _correr("m.rutaDeLogin(arg)", "a&volver=//evil.example#x")
    assert ruta == (
        "/?volver=%2Fautorizar%3Fsolicitud%3Da%2526volver%253D%252F%252Fevil.example%2523x"
    )


def test_redirect_to_rechaza_esquemas_peligrosos_y_rutas_relativas():
    seguras = [
        "https://claude.example/callback?code=1",
        "http://127.0.0.1:8976/callback?code=1",
        "cursor://anysphere.cursor-mcp/oauth/callback?code=1",
    ]
    inseguras = [
        "javascript:alert(1)",
        "JavaScript:alert(1)",
        "  java\tscript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "blob:https://claude.example/abc",
        "file:///etc/passwd",
        "/map",
        "//evil.example",
        "",
    ]
    resultado = _correr("arg.map((v) => m.redireccionSegura(v))", seguras + inseguras)
    assert resultado == [True] * len(seguras) + [False] * len(inseguras)


def test_el_servidor_de_desarrollo_no_proxya_la_pantalla_de_permiso():
    config = (ROOT / "frontend" / "vite.config.ts").read_text(encoding="utf-8")
    assert "'/oauth':" in config
    assert "'/mcp':" in config
    assert "'/autorizar'" not in config


@requires_build
def test_autorizar_sirve_el_shell_de_la_spa(client):
    """`GET /oauth/authorize` redirige acá: FastAPI tiene que devolver la SPA."""
    response = client.get("/autorizar?solicitud=abc")
    assert response.status_code == 200
    assert 'id="root"' in response.text
