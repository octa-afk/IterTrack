"""Funciones puras: fechas en hora de Córdoba, unidades y textos ajenos."""

import unicodedata
from datetime import UTC, date, datetime, time, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_TEXTO = 200
# Letras que se dibujan en blanco: no son de control, pero dejan un nombre invisible.
EN_BLANCO = "\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0"
# Período por defecto, igual al de los reportes de la API.
PERIODO_POR_DEFECTO = timedelta(hours=24)


def _zona() -> tzinfo:
    try:
        return ZoneInfo("America/Argentina/Cordoba")
    except (ZoneInfoNotFoundError, ValueError):
        # Argentina no tiene horario de verano: sin tzdata, UTC-3 es exacto.
        return timezone(timedelta(hours=-3))


ZONA = _zona()


class ErrorFecha(ValueError):
    pass


def leer_fecha(texto: str, *, fin: bool = False) -> datetime:
    """Una fecha que escribió la persona. Sin zona es hora de Córdoba.

    Un día sin hora (`YYYY-MM-DD`) empieza a las 00:00, o termina al final del
    día si `fin`.
    """
    texto = texto.strip()
    try:
        if len(texto) == 10:
            momento = datetime.combine(date.fromisoformat(texto), time.max if fin else time.min)
        else:
            momento = datetime.fromisoformat(texto)
    except ValueError:
        raise ErrorFecha(
            "Fecha inválida: usá YYYY-MM-DD o YYYY-MM-DDTHH:MM (hora de Córdoba)."
        ) from None
    return momento if momento.tzinfo else momento.replace(tzinfo=ZONA)


def periodo(
    desde: str | None, hasta: str | None, ahora: datetime | None = None
) -> tuple[datetime, datetime]:
    fin = leer_fecha(hasta, fin=True) if hasta else (ahora or datetime.now(UTC))
    inicio = leer_fecha(desde) if desde else fin - PERIODO_POR_DEFECTO
    return inicio, fin


def periodo_abierto(
    desde: str | None, hasta: str | None
) -> tuple[datetime | None, datetime | None]:
    """Como `periodo`, en UTC y sin valores por defecto: un lado que falta queda abierto."""
    # En UTC: antes de 1920 Córdoba tiene segundos en la zona y la API no los acepta.
    inicio = leer_fecha(desde).astimezone(UTC) if desde else None
    fin = leer_fecha(hasta, fin=True).astimezone(UTC) if hasta else None
    if inicio and fin and inicio > fin:
        raise ErrorFecha("`desde` no puede ser posterior a `hasta`.")
    return inicio, fin


def momento_api(texto: str) -> datetime:
    """Una fecha que devolvió la API. Sin zona es UTC, como la guarda la base."""
    momento = datetime.fromisoformat(texto)
    return momento if momento.tzinfo else momento.replace(tzinfo=UTC)


def hora_local(momento: datetime | str | None) -> str | None:
    if momento is None:
        return None
    if isinstance(momento, str):
        momento = momento_api(momento)
    return momento.astimezone(ZONA).isoformat(timespec="seconds")


def km(metros: float) -> float:
    return round(metros / 1000, 2)


def minutos(segundos: float) -> float:
    return round(segundos / 60, 1)


def minutos_entre(inicio: str | None, fin: str | None) -> float | None:
    """Minutos entre dos fechas de la API; `None` si falta una o están al revés."""
    if inicio is None or fin is None:
        return None
    segundos = (momento_api(fin) - momento_api(inicio)).total_seconds()
    return minutos(segundos) if segundos >= 0 else None


def limpiar_texto(texto: Any, maximo: int = MAX_TEXTO) -> str | None:
    """Un texto cargado por terceros, sin caracteres invisibles y acotado.

    Saca los de control y de formato (incluidos los que invierten el sentido de
    lectura), junta los espacios y recorta.
    """
    if texto is None:
        return None
    visibles = (
        " " if c.isspace() else c
        for c in str(texto)
        if c.isspace() or (unicodedata.category(c) not in ("Cc", "Cf") and c not in EN_BLANCO)
    )
    return " ".join("".join(visibles).split())[:maximo].rstrip()


def normalizar_patente(patente: str) -> str:
    return "".join(patente.split()).replace("-", "").upper()
