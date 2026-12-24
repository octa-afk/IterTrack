"""Recorta un volcado JSONL de Photon a una caja geográfica (stdin -> stdout).

Sólo usa la biblioteca estándar. Las líneas que no son lugares (cabecera,
países) pasan intactas; un lugar queda si su centroide cae en la caja. No filtra
por tipo: calles, POI y puntos de dirección con altura se conservan.

Uso: python3 -I filtrar_photon.py minlon,minlat,maxlon,maxlat < entrada > salida
"""

import json
import sys


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    min_lon, min_lat, max_lon, max_lat = (float(v) for v in sys.argv[1].split(","))
    kept = total = 0
    for line in sys.stdin:
        try:
            doc = json.loads(line)
        except ValueError:
            continue
        if doc.get("type") != "Place":
            sys.stdout.write(line)
            continue
        places = [
            p
            for p in doc["content"]
            if min_lon <= p["centroid"][0] <= max_lon and min_lat <= p["centroid"][1] <= max_lat
        ]
        total += len(doc["content"])
        if places:
            kept += len(places)
            doc["content"] = places
            sys.stdout.write(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"lugares: {kept} de {total}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
