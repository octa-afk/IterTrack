"""Genera las direcciones de las paradas de demo.

El seed sólo conoce coordenadas del circuito; para que el panel muestre una calle
en lugar de «Parada 2 · ABC123», se busca una vez la dirección de cada punto con la
geocodificación inversa de Nominatim (datos de OpenStreetMap, ODbL) y se guarda en
`scripts/demo_addresses.json`. El seed lee ese archivo y nunca sale a la red. Es una
herramienta de mantenimiento, no parte del arranque: volver a correrla sólo hace falta
si cambian los circuitos, la cantidad de camiones o el reparto de las paradas.

La instancia pública de Nominatim admite 1 pedido por segundo y exige identificarse.

Usage:
    env/bin/python -m scripts.generate_demo_addresses
"""

import json
import time

import requests

from scripts.seed_demo import (
    DEFAULT_BASE_ID,
    DEFAULT_BASE_PLATE,
    DEFAULT_TRUCK_COUNT,
    DEMO_ADDRESSES_FILE,
    coordenada_clave,
    puntos_de_viaje,
)
from scripts.simulate_trucks import build_truck_configs, truck_plates

NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
USER_AGENT = "IterTrack-demo-addresses/1.0 (+https://github.com/octa-afk/IterTrack)"
PAUSA_S = 1.1


def formatear(address: dict[str, str]) -> str | None:
    """«Calle 123, Barrio» a partir de la respuesta de Nominatim.

    Sin calle mapeada (un punto dentro de un barrio cerrado, por ejemplo) se usa el
    lugar: «Country Campo de Vuelo, Jardines del Valle».
    """
    barrio = address.get("suburb") or address.get("neighbourhood") or address.get("quarter")
    calle = address.get("road") or address.get("pedestrian") or address.get("footway")
    if not calle:
        lugar = address.get("quarter") or address.get("neighbourhood") or address.get("suburb")
        if not lugar:
            return None
        return f"{lugar}, {barrio}" if barrio and barrio != lugar else lugar
    if address.get("house_number"):
        calle = f"{calle} {address['house_number']}"
    return f"{calle}, {barrio}" if barrio else calle


def buscar(lat: float, lng: float) -> str | None:
    params: dict[str, str | float | int] = {
        "format": "jsonv2",
        "lat": lat,
        "lon": lng,
        "zoom": 18,
        "accept-language": "es",
    }
    response = requests.get(
        NOMINATIM_URL,
        params=params,
        headers={"User-Agent": USER_AGENT},
        timeout=30,
    )
    response.raise_for_status()
    return formatear(response.json().get("address", {}))


def main() -> int:
    configs = build_truck_configs(
        base_id=DEFAULT_BASE_ID,
        base_plate=DEFAULT_BASE_PLATE,
        count=DEFAULT_TRUCK_COUNT,
        plates=truck_plates(),
    )
    direcciones: dict[str, str] = {}
    for puntos in puntos_de_viaje(configs):
        for lat, lng in puntos:
            clave = coordenada_clave(lat, lng)
            if clave in direcciones:
                continue
            direccion = buscar(lat, lng)
            time.sleep(PAUSA_S)
            if direccion is None:
                print(f"⚠️  {clave}: sin calle; queda la etiqueta genérica")
                continue
            direcciones[clave] = direccion
            print(f"✅ {clave}: {direccion}")
    DEMO_ADDRESSES_FILE.write_text(
        json.dumps(direcciones, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
