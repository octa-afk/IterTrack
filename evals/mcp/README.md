# Evaluaciones del MCP

Veinte preguntas de un dueño de flota con respuesta conocida, para medir si un modelo elige bien la herramienta y contesta bien. Sirven para encontrar descripciones confusas y datos que faltan.

- `flota.py`: la flota inventada. El reloj queda fijo en el miércoles 16/12/2026 a las 15:00, así «ayer» y las respuestas no cambian.
- `consultar.py`: el MCP real sobre esa flota, en memoria. No usa red ni una base externa.
- `preguntas.json`: preguntas, consultas aceptadas y qué tiene que decir la respuesta.
- `corregir.py`: corrige lo exacto y marca lo que hay que leer.

Necesita `time-machine`, que no es dependencia de la app: `env/bin/pip install time-machine`.

```bash
env/bin/python -m evals.mcp.consultar listar
EVAL_REGISTRO=registro.jsonl env/bin/python -m evals.mcp.consultar llamar p01 flota_en_vivo '{}'
env/bin/python -m evals.mcp.corregir respuestas.jsonl registro.jsonl
```

Quien contesta sólo tiene que ver las preguntas, la fecha y lo que devuelve `consultar`: nunca `preguntas.json` ni `flota.py`, que tienen las respuestas.

## Resultados

| Fecha | Versión | Bien | Qué se encontró |
|---|---|---|---|
| 29/12/2026 | `11a16ec` | 20 de 20 | Faltan las horas de llegada (p16) y filtrar viajes por fecha (p15); las alertas no dicen la patente y no hay total de la flota |
| 29/12/2026 | viajes por fecha y horarios | 20 de 20 | p15 filtra por fecha y p16 contesta la hora (antes, que no había dato). Falta la patente en las alertas, el total de la flota y saber si una detención o un exceso siguen en curso |
| 29/12/2026 | en curso, totales y patente en alertas | 20 de 20 | p04 recibe el total ya sumado, p08 y p10 saben que sigue en curso y p19 afirma en qué camión está el equipo. `recorridos` no avisa si un tramo terminó porque el equipo dejó de reportar (p12) |

Entre las corridas cambió lo que se espera: p15 y p16 en la segunda, y p19 en la tercera, con el equipo ya instalado en un camión. En la tercera, el corrector marcó mal p06 porque no aceptaba «4 min 50 s»; se corrigió el patrón y se volvieron a corregir las mismas respuestas.

Es una sola corrida, con diez preguntas por sesión: sirve para encontrar problemas, no como medida estadística.
