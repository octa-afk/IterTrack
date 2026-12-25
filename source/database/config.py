import re
from urllib.parse import urlsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# A short key lets anyone forge an HS256 token and impersonate an admin, so the
# application refuses to start with one instead of failing silently in production.
MIN_SECRET_KEY_LENGTH = 32


class Settings(BaseSettings):
    database_url: str
    secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    # Límite de intentos: fallos de login por minuto y registros por hora.
    login_max_failures_per_user: int = 5
    login_max_failures_per_ip: int = 20
    register_max_per_hour: int = 10

    # Swagger (`/docs`), ReDoc y `/openapi.json` publican el mapa completo de la
    # API a cualquiera, sin cuenta. Quedan apagados salvo que se pidan: en
    # desarrollo se prenden con `ENABLE_DOCS=true`.
    enable_docs: bool = False

    # Un visitante de la demo entra con un click sin leer el README. El flag
    # vive acá y no en el frontend para que la misma imagen sirva a un cliente
    # real con la demo apagada.
    #
    # `demo_username`/`demo_password` son la cuenta que se publica en /config:
    # una de solo lectura (`member`). Las credenciales de `demo_admin_*` son
    # para el seed y la operación y NUNCA salen del servidor: con el admin
    # público, cualquiera podía borrar el historial o desactivar camiones.
    demo_mode: bool = False
    demo_username: str = ""
    demo_password: str = ""
    demo_admin_username: str = ""
    demo_admin_password: str = ""

    # Geocoding de direcciones (destinos). `none` deja todo destino pendiente de
    # revisión manual, que es el comportamiento seguro por defecto: sin proveedor
    # configurado no se llama a ningún servicio externo.
    # Valores: none | nominatim.
    geocoder_provider: str = "none"
    geocoder_url: str = "https://nominatim.openstreetmap.org"
    photon_url: str = "https://photon.komoot.io"
    geocoder_user_agent: str = "IterTrack/1.0 (fleet telemetry; contacto@itertrack.local)"

    # Zona horaria de las fechas en los CSV de Reportes (el JSON siempre va en UTC).
    report_timezone: str = "America/Argentina/Cordoba"

    # Ruteo por calles entre la posición del camión y las paradas del viaje.
    # `none` deja el mapa con la línea recta entre destinos. Valores: none | osrm.
    # `routing_url` acepta una instancia propia: el servidor público de OSRM es
    # solo para la demo.
    routing_provider: str = "none"
    routing_url: str = "https://router.project-osrm.org"

    # Gateway TCP para equipos Teltonika (`python -m source.gateway`). Los
    # límites existen porque el puerto queda expuesto a internet y el IMEI no es
    # un secreto.
    gateway_host: str = "0.0.0.0"
    gateway_port: int = 5027
    gateway_max_packet_bytes: int = 64 * 1024
    gateway_idle_timeout_s: float = 300.0
    gateway_max_connections: int = 500
    gateway_max_connections_per_ip: int = 20

    # Servidor MCP remoto (`/mcp`) y su OAuth. Es el origen público de la app, por
    # ejemplo `https://flota.example.com`; vacío lo deja apagado. `mcp_include_names`
    # agrega chofer y destinatario a lo que se le entrega al proveedor de la IA.
    mcp_public_url: str = ""
    mcp_include_names: bool = False

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("database_url")
    @classmethod
    def _normalize_database_url(cls, value: str) -> str:
        """Accept the scheme managed platforms hand out instead of a driver URL.

        Render, Railway and Heroku expose `postgres://` or `postgresql://`, which
        SQLAlchemy rejects because it cannot pick a driver from them.
        """
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg2://" + value[len(prefix) :]
        return value

    @field_validator("mcp_public_url")
    @classmethod
    def _validate_mcp_public_url(cls, value: str) -> str:
        """Un origen exacto: es el `issuer` y los clientes lo comparan letra por letra."""
        value = value.strip()
        if not value:
            return ""
        match = re.fullmatch(r"(https?)://([a-z0-9.-]+|\[::1\])(:[0-9]{1,5})?", value)
        if not match or (
            match[1] == "http" and match[2] not in ("localhost", "127.0.0.1", "[::1]")
        ):
            raise ValueError(
                "MCP_PUBLIC_URL tiene que ser un origen https en minúsculas y sin ruta ni barra "
                "final, por ejemplo https://flota.example.com (http sólo en localhost)."
            )
        port = urlsplit(value).port
        if port == (443 if match[1] == "https" else 80):
            raise ValueError("MCP_PUBLIC_URL no tiene que llevar el puerto por defecto.")
        return value

    @property
    def demo_enabled(self) -> bool:
        """Solo hay demo si el flag está encendido y hay cuenta pública que dar."""
        return (
            self.demo_mode
            and bool(self.demo_username)
            and bool(self.demo_password)
        )

    @field_validator("secret_key")
    @classmethod
    def _validate_secret_key(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters. "
                "A short key lets anyone forge an admin JWT."
            )
        return stripped


settings = Settings()
