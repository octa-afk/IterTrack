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

    # TLS del gateway: el IMEI no es secreto, así que sin cifrado cualquiera que
    # lo conozca puede inyectar puntos para ese camión. El FMC125 soporta
    # TLS/DTLS desde firmware 03.27.02 (parámetro 2020 del configurador). Un
    # certificado autofirmado alcanza: sólo lo valida el equipo, no un browser.
    # Al activarlo, TODOS los equipos deben hablar TLS (no hay puerto mixto).
    gateway_tls_enabled: bool = False
    gateway_tls_cert_file: str = ""
    gateway_tls_key_file: str = ""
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
