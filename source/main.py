from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from math import isfinite
from pathlib import Path
from typing import Any, TypedDict

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from source.database.config import settings
from source.services.alerts import router as alerts_router
from source.services.auth import router as auth_router
from source.services.destinations import depots_router, destinations_router, trips_router
from source.services.destinations import router as chargers_router
from source.services.devices import router as devices_router
from source.services.geofences import router as geofences_router
from source.services.google_login import router as google_router
from source.services.oauth import resource_url
from source.services.oauth import router as oauth_router
from source.services.organizations import router as organizations_router
from source.services.reports import router as reports_router
from source.services.security_headers import SecurityHeadersMiddleware
from source.services.tracking import org_router
from source.services.tracking import router as tracking_router

# Built React app (Vite). Build it with: npm --prefix frontend run build
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
STATIC_DIR = Path(__file__).resolve().parent / "static"
FAVICON = STATIC_DIR / "isologo.png"
MANIFEST = STATIC_DIR / "manifest.webmanifest"
PWA_ICONS = {
    "icon-192.png": STATIC_DIR / "icons" / "icon-192.png",
    "icon-512.png": STATIC_DIR / "icons" / "icon-512.png",
    "icon-maskable-512.png": STATIC_DIR / "icons" / "icon-maskable-512.png",
    "apple-touch-icon.png": STATIC_DIR / "icons" / "apple-touch-icon.png",
}


class DocsUrls(TypedDict):
    docs_url: str | None
    redoc_url: str | None
    openapi_url: str | None


def docs_urls(enabled: bool) -> DocsUrls:
    """URLs de la documentación interactiva; `None` las quita de la API."""
    if enabled:
        return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


def _json_safe(value: Any) -> Any:
    """Reemplaza NaN e Infinity por texto: JSON no los admite."""
    if isinstance(value, float) and not isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    return value


class McpGate:
    """Rutas del MCP remoto: `404` salvo que el arranque haya encendido el servidor."""

    PATHS = (
        "/mcp",
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-authorization-server",
        "/oauth/register",
        "/oauth/authorize",
        "/oauth/token",
        "/oauth/revoke",
    )

    def __init__(self) -> None:
        self.server: ASGIApp | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        target = self.server or JSONResponse({"detail": "Not Found"}, status_code=404)
        await target(scope, receive, send)


mcp_gate = McpGate()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if not settings.mcp_public_url:
        yield
        return
    # Se importa acá porque el SDK de MCP ocupa unos 27 MB: apagado no cuesta nada.
    from source.mcp.montaje import servir_mcp

    # Un servidor nuevo por arranque: su gestor de sesiones sólo corre una vez.
    async with servir_mcp(
        app, settings.mcp_public_url, nombres=settings.mcp_include_names
    ) as mcp_gate.server:
        try:
            yield
        finally:
            mcp_gate.server = None


app = FastAPI(lifespan=lifespan, **docs_urls(settings.enable_docs))
app.add_middleware(SecurityHeadersMiddleware)


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """El `422` de FastAPI, sin romperse con un NaN o un Infinity.

    La respuesta devuelve el valor rechazado: con uno de esos números no se
    podía serializar y el pedido terminaba en `500`.
    """
    return JSONResponse(
        status_code=422,
        content={"detail": _json_safe(jsonable_encoder(exc.errors()))},
    )

app.include_router(tracking_router)
app.include_router(org_router)
app.include_router(auth_router)
app.include_router(google_router)
app.include_router(devices_router)
app.include_router(alerts_router)
app.include_router(organizations_router)
app.include_router(chargers_router)
app.include_router(depots_router)
app.include_router(trips_router)
app.include_router(destinations_router)
app.include_router(reports_router)
app.include_router(geofences_router)
app.include_router(oauth_router)
for path in McpGate.PATHS:
    app.router.routes.append(Route(path, endpoint=mcp_gate, include_in_schema=False))

class HashedAssets(StaticFiles):
    """Archivos con el hash en el nombre: nunca cambian, el navegador no los vuelve a pedir."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


# Only the hashed build assets are exposed as files; every route is answered
# with index.html so React Router owns the client-side routing.
app.mount(
    "/assets",
    HashedAssets(directory=FRONTEND_DIST / "assets", check_dir=False),
    name="assets",
)


def _index() -> FileResponse:
    target = FRONTEND_DIST / "index.html"
    if not target.is_file():
        raise HTTPException(
            status_code=503,
            detail="Frontend build not found. Run: npm --prefix frontend run build",
        )
    # El index nombra los archivos de la versión actual: se revalida siempre.
    return FileResponse(target, headers={"Cache-Control": "no-cache"})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/config")
def client_config():
    """Public client configuration, read before anyone authenticates.

    When `DEMO_MODE` is on this exposes the demo account, which is public by
    design: it is the whole point of a demo. The published account is the
    read-only `member` (`DEMO_USERNAME`/`DEMO_PASSWORD`); the demo admin
    credentials never leave the server. When the flag is off, not even the
    username leaves the server.
    """
    origin = settings.mcp_public_url
    mcp = {"enabled": bool(origin), "url": resource_url(origin) if origin else None}
    google = {"enabled": settings.google_enabled}
    if not settings.demo_enabled:
        return {"demo": {"enabled": False}, "mcp": mcp, "google": google}
    return {
        "mcp": mcp,
        "google": google,
        "demo": {
            "enabled": True,
            "username": settings.demo_username,
            "password": settings.demo_password,
        }
    }


@app.get("/")
def root():
    return _index()


@app.get("/map")
def view_map():
    return _index()


@app.get("/fleet")
def view_fleet():
    """Sección Camiones. No puede vivir en /trucks: ese path es la API JSON."""
    return _index()


@app.get("/viajes")
def view_trips():
    """Sección Rutas. `/trips` es la API de viajes, por eso la página usa /viajes."""
    return _index()


@app.get("/geocercas")
def view_geofences():
    """Sección Geocercas. `/geofences` es la API, por eso la página usa /geocercas."""
    return _index()


@app.get("/reportes")
def view_reports():
    """Sección Reportes. `/reports` es la API de reportes, por eso la página usa /reportes."""
    return _index()


@app.get("/ajustes")
def view_settings():
    return _index()


@app.get("/autorizar")
def view_authorize():
    """Pantalla de permiso para una aplicación externa. La API es `/oauth/consent`."""
    return _index()


@app.get("/register")
def view_register():
    return _index()


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(FAVICON)


@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    return FileResponse(MANIFEST, media_type="application/manifest+json")


@app.get("/apple-touch-icon.png", include_in_schema=False)
def apple_touch_icon():
    return FileResponse(PWA_ICONS["apple-touch-icon.png"], media_type="image/png")


@app.get("/icons/{filename}", include_in_schema=False)
def pwa_icon(filename: str):
    target = PWA_ICONS.get(filename)
    if target is None:
        raise HTTPException(status_code=404, detail="Icon not found")
    return FileResponse(target, media_type="image/png")
