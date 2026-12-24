"""Topes de tamaño: lo que Caddy corta y lo que el esquema corta."""

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from source.schemas.destination import TripCreate

CADDYFILE = Path(__file__).resolve().parent.parent / "Caddyfile"


def _trip(**changes) -> TripCreate:
    stop = {"address": "á" * 300, "receiver": "á" * 120, "lat": -31.4167001, "lng": -64.1833001}
    return TripCreate(
        charger_id=1, departure_at=datetime.now(UTC), **{"stops": [stop] * 200, **changes}
    )


def test_caddy_limita_el_cuerpo_y_deja_pasar_el_viaje_mas_grande():
    match = re.search(r"request_body\s*\{\s*max_size\s+(\d+)KB", CADDYFILE.read_text("utf-8"))
    assert match, "el Caddyfile no limita el cuerpo: un pedido sin cuenta puede agotar la memoria"
    biggest = len(_trip(notes="á" * 2000).model_dump_json().encode())
    assert biggest < int(match[1]) * 1000


def test_las_notas_del_viaje_tienen_tope():
    with pytest.raises(ValidationError):
        _trip(notes="a" * 2001)
