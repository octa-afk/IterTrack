"""Compara las respuestas de un modelo con lo esperado en `preguntas.json`.

    python -m evals.mcp.corregir respuestas.jsonl registro.jsonl

`respuestas.jsonl` tiene un objeto `{"id": "p01", "respuesta": "..."}` por línea; el
registro lo escribe `consultar`. Lo que depende de la redacción se marca para leerlo.
"""

import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

PREGUNTAS = Path(__file__).with_name("preguntas.json")


def normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in sin_tildes if not unicodedata.combining(c)).lower()


def numeros(texto: str) -> list[float]:
    """Los números de un texto en español: 1.234,5 vale 1234.5 y 72.5 vale 72.5."""
    hallados = []
    for crudo in re.findall(r"\d+(?:[.,]\d+)*", texto):
        if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", crudo):
            crudo = crudo.replace(".", "")
        try:
            hallados.append(float(crudo.replace(",", ".")))
        except ValueError:
            continue
    return hallados


def _cumple(llamada: dict[str, Any], esperada: dict[str, Any]) -> bool:
    return (
        not llamada["error"] or esperada["herramienta"] == "flota_en_vivo"
    ) and llamada["herramienta"] == esperada["herramienta"] and all(
        re.search(patron, str(llamada["args"].get(clave, "")), re.IGNORECASE)
        for clave, patron in esperada["args"].items()
    )


def fallas(pregunta: dict[str, Any], respuesta: str, llamadas: list[dict[str, Any]]) -> list[str]:
    """Qué no coincide; vacío si está bien. `usa` admite cualquiera de sus opciones."""
    problemas = []
    if pregunta["usa"] and not any(_cumple(ll, e) for ll in llamadas for e in pregunta["usa"]):
        usadas = [f"{ll['herramienta']}{json.dumps(ll['args'], ensure_ascii=False)}" for ll in llamadas]
        problemas.append(f"consulta inesperada: {', '.join(usadas) or 'ninguna'}")
    texto = normalizar(respuesta)
    problemas += [
        f"no dice «{p}»" for p in pregunta["dice"] if not re.search(normalizar_patron(p), texto)
    ]
    problemas += [
        f"dice «{p}»" for p in pregunta["nunca"] if re.search(normalizar_patron(p), texto)
    ]
    valores = numeros(respuesta)
    problemas += [
        f"falta el número {n['valor']}"
        for n in pregunta["numeros"]
        if not any(abs(v - n["valor"]) <= n["tolerancia"] for v in valores)
    ]
    return problemas


def normalizar_patron(patron: str) -> str:
    # Sin pasar a minúsculas las clases de expresión regular (`\\W` no es `\\w`).
    return re.sub(r"\\.|.", lambda m: m[0] if m[0][0] == "\\" else normalizar(m[0]), patron)


def _leer(ruta: str) -> list[dict[str, Any]]:
    lineas = Path(ruta).read_text(encoding="utf-8").splitlines()
    return [json.loads(linea) for linea in lineas if linea.strip()]


def main(argumentos: list[str]) -> int:
    if len(argumentos) != 2:
        print(__doc__)
        return 2
    respuestas = {r["id"]: r["respuesta"] for r in _leer(argumentos[0])}
    registro = _leer(argumentos[1])
    preguntas = json.loads(PREGUNTAS.read_text(encoding="utf-8"))
    bien = 0
    for pregunta in preguntas:
        respuesta = respuestas.get(pregunta["id"])
        llamadas = [ll for ll in registro if ll["pregunta"] == pregunta["id"]]
        problemas = ["sin respuesta"] if respuesta is None else fallas(pregunta, respuesta, llamadas)
        bien += not problemas
        print(f"{'BIEN' if not problemas else 'MAL '} {pregunta['id']} {pregunta['pregunta']}")
        for problema in problemas:
            print(f"       {problema}")
        if pregunta["revisar"]:
            print(f"       revisar a mano: {pregunta['revisar']}")
    print(f"\n{bien} de {len(preguntas)} bien")
    return 0 if bien == len(preguntas) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
