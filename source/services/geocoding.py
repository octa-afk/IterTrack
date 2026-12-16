"""Dirección -> coordenada, detrás de una interfaz.

El proveedor es intercambiable a propósito: en desarrollo no hay proveedor
(`none`) o se usa un servicio de OpenStreetMap (Nominatim o Photon); en el
lanzamiento se evalúa Google. El dominio
—`TripStop`, `AddressCache`— no sabe cuál está detrás.

La política pública de Nominatim limita a 1 request por segundo, un solo hilo y
4 requests por minuto para scripts periódicos. Por eso el proveedor se
autolimita y, sobre todo, por eso la caché no es una optimización: es el
requisito que hace usable cualquier proveedor.
"""

import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from typing import Protocol

import httpx

from source.database.config import settings

NOMINATIM_MIN_INTERVAL_S = 1.0

# Una sola conexión reutilizada: abrir TCP + TLS en cada pedido cuesta ~800 ms
# contra Photon, el doble de lo que tarda la búsqueda en sí (~350 ms).
_http_lock = threading.Lock()
_http_client: httpx.Client | None = None


def _http() -> httpx.Client:
    global _http_client
    with _http_lock:
        if _http_client is None:
            _http_client = httpx.Client(
                limits=httpx.Limits(max_keepalive_connections=2, keepalive_expiry=60.0)
            )
        return _http_client


@dataclass(frozen=True)
class GeoResult:
    lat: float
    lng: float
    provider: str
    confidence: float | None = None


@dataclass(frozen=True)
class GeoSuggestion:
    """Un lugar real para ofrecer mientras se escribe un destino."""

    label: str
    lat: float
    lng: float
    # El lugar o la calle con número, y debajo barrio, ciudad y provincia: la
    # pantalla los muestra en dos renglones. `label` es los dos juntos.
    primary: str = ""
    secondary: str = ""


class Geocoder(Protocol):
    name: str

    def geocode(self, address: str) -> GeoResult | None: ...

    def search(self, query: str, limit: int = 5) -> list[GeoSuggestion]: ...


class NullGeocoder:
    """Sin proveedor configurado: todo destino queda pendiente de revisión."""

    name = "none"

    def geocode(self, address: str) -> GeoResult | None:
        return None

    def search(self, query: str, limit: int = 5) -> list[GeoSuggestion]:
        return []


class NominatimGeocoder:
    """Cliente mínimo de Nominatim con autolimitación a 1 request/segundo."""

    name = "nominatim"

    def __init__(
        self,
        base_url: str | None = None,
        user_agent: str | None = None,
        timeout: float = 5.0,
        country_codes: str = "ar",
    ) -> None:
        self.base_url = (base_url or settings.geocoder_url).rstrip("/")
        self.user_agent = user_agent or settings.geocoder_user_agent
        self.timeout = timeout
        self.country_codes = country_codes
        self._lock = threading.Lock()
        self._last_call = 0.0

    def _throttle(self) -> None:
        with self._lock:
            wait = NOMINATIM_MIN_INTERVAL_S - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()

    def geocode(self, address: str) -> GeoResult | None:
        self._throttle()
        try:
            response = httpx.get(
                f"{self.base_url}/search",
                params={
                    "q": address,
                    "format": "jsonv2",
                    "limit": 1,
                    "countrycodes": self.country_codes,
                },
                headers={"User-Agent": self.user_agent},
                timeout=self.timeout,
            )
        except httpx.HTTPError:
            # Un proveedor caído no puede romper la importación: el destino
            # queda pendiente y se resuelve a mano.
            return None
        if response.status_code != 200:
            return None
        try:
            results = response.json()
        except ValueError:
            return None
        if not results:
            return None
        first = results[0]
        try:
            lat = float(first["lat"])
            lng = float(first["lon"])
        except (KeyError, TypeError, ValueError):
            return None
        importance = first.get("importance")
        return GeoResult(
            lat=lat,
            lng=lng,
            provider=self.name,
            confidence=float(importance) if importance is not None else None,
        )


    def search(self, query: str, limit: int = 5) -> list[GeoSuggestion]:
        self._throttle()
        try:
            response = httpx.get(
                f"{self.base_url}/search",
                params={
                    "q": query,
                    "format": "jsonv2",
                    "limit": limit,
                    "countrycodes": self.country_codes,
                },
                headers={"User-Agent": self.user_agent},
                timeout=self.timeout,
            )
            results = response.json() if response.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            return []
        suggestions: list[GeoSuggestion] = []
        for item in results if isinstance(results, list) else []:
            try:
                partes = [p.strip() for p in str(item["display_name"]).split(",") if p.strip()]
                # La última es el país (todo es Argentina): no aporta nada.
                if len(partes) > 1 and partes[-1].lower() == "argentina":
                    partes = partes[:-1]
                suggestions.append(
                    GeoSuggestion(
                        label=", ".join(partes),
                        lat=float(item["lat"]),
                        lng=float(item["lon"]),
                        primary=partes[0] if partes else "",
                        secondary=", ".join(partes[1:]),
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue
        return suggestions


class PhotonGeocoder:
    """Photon (OpenStreetMap), pensado para sugerir mientras se escribe.

    A diferencia de la instancia pública de Nominatim, que desaconseja el
    autocompletado, Photon existe para eso. Se sesga hacia Córdoba (`lat`/`lon`)
    sin excluir el resto del país.
    """

    name = "photon"

    def __init__(
        self,
        base_url: str | None = None,
        user_agent: str | None = None,
        timeout: float = 5.0,
        country_code: str = "AR",
        bias: tuple[float, float] = (-31.4167, -64.1833),
    ) -> None:
        self.base_url = (base_url or settings.photon_url).rstrip("/")
        self.user_agent = user_agent or settings.geocoder_user_agent
        self.timeout = timeout
        self.country_code = country_code
        self.bias = bias

    @staticmethod
    def _partes(properties: dict) -> tuple[str, str]:
        """(lugar o calle con número, barrio · ciudad · provincia)."""
        calle = properties.get("street")
        numero = properties.get("housenumber")
        nombre = properties.get("name")
        if calle:
            primera = f"{calle} {numero}".strip() if numero else str(nombre or calle)
        else:
            primera = str(nombre or "")
        resto: list[str] = []
        for parte in (
            properties.get("district") or properties.get("locality"),
            properties.get("city") or properties.get("county"),
            properties.get("state"),
        ):
            if parte and str(parte) != primera and str(parte) not in resto:
                resto.append(str(parte))
        return primera, ", ".join(resto)

    @staticmethod
    def _label(properties: dict) -> str:
        primera, resto = PhotonGeocoder._partes(properties)
        return ", ".join(p for p in (primera, resto) if p)

    def search(self, query: str, limit: int = 5) -> list[GeoSuggestion]:
        try:
            response = _http().get(
                f"{self.base_url}/api/",
                params={
                    "q": query,
                    # Pide de más: los de otros países se descartan abajo.
                    "limit": limit * 2,
                    "lat": self.bias[0],
                    "lon": self.bias[1],
                },
                headers={"User-Agent": self.user_agent},
                timeout=self.timeout,
            )
            features = response.json().get("features", []) if response.status_code == 200 else []
        except (httpx.HTTPError, ValueError, AttributeError):
            return []
        suggestions: list[GeoSuggestion] = []
        for feature in features:
            try:
                properties = feature["properties"]
                if properties.get("countrycode", self.country_code) != self.country_code:
                    continue
                lng, lat = feature["geometry"]["coordinates"][:2]
                primera, resto = self._partes(properties)
                if not primera:
                    continue
                suggestions.append(
                    GeoSuggestion(
                        label=", ".join(p for p in (primera, resto) if p),
                        lat=float(lat),
                        lng=float(lng),
                        primary=primera,
                        secondary=resto,
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue
            if len(suggestions) >= limit:
                break
        return suggestions

    def geocode(self, address: str) -> GeoResult | None:
        found = self.search(address, limit=1)
        if not found:
            return None
        return GeoResult(lat=found[0].lat, lng=found[0].lng, provider=self.name)


def get_geocoder() -> Geocoder:
    """Dependencia de FastAPI: los tests la sobrescriben y nunca salen a la red."""
    provider = (settings.geocoder_provider or "none").strip().lower()
    if provider == "nominatim":
        return NominatimGeocoder()
    if provider == "photon":
        return PhotonGeocoder()
    return NullGeocoder()


def normalize_address(address: str) -> str:
    """Clave de caché: sin acentos, minúsculas, espacios colapsados.

    "Av. Colón 1234" y "AV COLON 1234" tienen que pegarle a la misma fila; si no,
    la caché se llena de duplicados y cada importación vuelve a geocodificar.
    """
    text = unicodedata.normalize("NFD", address)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = text.lower()
    text = re.sub(r"[.,;]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()
