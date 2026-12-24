#!/usr/bin/env bash
# Consultas de humo contra OSRM y Photon ya levantados (docker-compose.mapas.yml).
# Imprime lo que devuelve cada servicio para direcciones y lugares reales.
# Uso: [OSRM_PORT=5001] [PHOTON_PORT=2322] scripts/mapas/probar.sh
set -euo pipefail
OSRM="http://127.0.0.1:${OSRM_PORT:-5001}"
PHOTON="http://127.0.0.1:${PHOTON_PORT:-2322}"

python3 -I - "$OSRM" "$PHOTON" <<'PY'
import json, sys, time, urllib.parse, urllib.request

osrm, photon = sys.argv[1:3]

def get(url):
    t = time.time()
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.load(r), (time.time() - t) * 1000

print("== Rutas (OSRM) ==")
rutas = {
    "Plaza San Martin -> Nueva Cordoba (Gral. Paz y Bv. Illia)": ((-64.1888, -31.4201), (-64.1862, -31.4236)),
    "Plaza San Martin -> Alta Cordoba (Av. Maipu y Rosario de Santa Fe)": ((-64.1888, -31.4201), (-64.1790, -31.3980)),
    "Cordoba -> Rosario": ((-64.1888, -31.4201), (-60.6393, -32.9468)),
}
for nombre, (a, b) in rutas.items():
    d, ms = get(f"{osrm}/route/v1/driving/{a[0]},{a[1]};{b[0]},{b[1]}?overview=full&geometries=geojson")
    r = d["routes"][0]
    print(f"{nombre}: {r['distance']/1000:.1f} km, {r['duration']/60:.0f} min, {len(r['geometry']['coordinates'])} puntos, {ms:.0f} ms")

print("\n== Sugerencias (Photon) ==")
for q in ["Av. Colón 1234", "Plaza España", "Rafael Núñez", "Patio Olmos", "Dino Mall",
          "shopping Córdoba", "café Nueva Córdoba", "YPF", "Carrefour",
          "San Martín 1500 Rosario", "Av. San Martín 1000 Mendoza", "Av. Corrientes 1500 Buenos Aires"]:
    d, ms = get(f"{photon}/api/?" + urllib.parse.urlencode({"q": q, "limit": 5, "lat": -31.4167, "lon": -64.1833, "lang": "es"}))
    feats = d.get("features", [])
    print(f"\n'{q}' -> {len(feats)} resultados ({ms:.0f} ms)")
    for f in feats[:5]:
        p = f["properties"]; lon, lat = f["geometry"]["coordinates"][:2]
        print("  -", p.get("name") or p.get("street"), p.get("housenumber", ""), "|", p.get("street", ""), "|", p.get("city") or p.get("county"), "|", p.get("state"), f"| {p.get('osm_key')}={p.get('osm_value')} ({lat:.4f},{lon:.4f})")
PY
