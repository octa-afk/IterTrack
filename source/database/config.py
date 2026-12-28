import re
from urllib.parse import urlsplit

from pydantic import ValidationInfo, field_validator, model_validator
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

    # «Continuar con Google» (`/auth/google`). Se enciende con las tres juntas y
    # queda apagado con las tres vacías; `google_public_url` es el origen público
    # de la app, con las mismas reglas que `mcp_public_url`.
    google_client_id: str = ""
    google_client_secret: str = ""
    google_public_url: str = ""

    # `hide_input_in_errors`: un error de configuración no puede imprimir los
    # valores (claves, contraseña de la base) en el log de arranque.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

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

    @field_validator("mcp_public_url", "google_public_url")
    @classmethod
    def _validate_public_origin(cls, value: str, info: ValidationInfo) -> str:
        """Un origen exacto: es el `issuer` del MCP y la base de la vuelta de Google,
        y ambos se comparan letra por letra."""
        name = str(info.field_name).upper()
        value = value.strip()
        if not value:
            return ""
        match = re.fullmatch(r"(https?)://([a-z0-9.-]+|\[::1\])(:[0-9]{1,5})?", value)
        if not match or (
            match[1] == "http" and match[2] not in ("localhost", "127.0.0.1", "[::1]")
        ):
            raise ValueError(
                f"{name} tiene que ser un origen https en minúsculas y sin ruta ni barra "
                "final, por ejemplo https://flota.example.com (http sólo en localhost)."
            )
        port = urlsplit(value).port
        if port == (443 if match[1] == "https" else 80):
            raise ValueError(f"{name} no tiene que llevar el puerto por defecto.")
        return value

    @field_validator("google_client_id", "google_client_secret")
    @classmethod
    def _strip_google_credentials(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def _require_complete_google_config(self) -> "Settings":
        values = (self.google_client_id, self.google_client_secret, self.google_public_url)
        if any(values) and not all(values):
            raise ValueError(
                "GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET y GOOGLE_PUBLIC_URL van juntas: "
                "completá las tres o dejá las tres vacías."
            )
        return self

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id)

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
