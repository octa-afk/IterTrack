# Geocercas (primera versión: seguridad)

Avisar cuando un camión sale de una zona fuera del horario permitido, por ejemplo
de la base entre las 22 y las 6. Cada entrada y salida queda guardada, haya aviso
o no. Estado: **backend y pantalla implementados**; faltan el escenario
del simulador y el envío al celular.

Test runner: `make test` (pytest, SQLite en memoria).

## Alcance

Entra: zonas circulares por organización, eventos de entrada y salida, marca de
alerta según horario, API y pantalla.

No entra: polígonos, desvío de ruta, días de la semana, tiempo de permanencia y
el envío al celular. El envío es la tarea siguiente y leerá los eventos marcados
como alerta.

## Specs

### Datos

- S1 — `Geofence`: `id`, `organization_id`, `name` (único por organización), `lat`, `lng`, `radius_m` (150 a 5000), `alert_on_exit` (default `true`), `alert_on_enter` (default `false`), `alert_from` y `alert_to` (hora local, ambas o ninguna, distintas entre sí), `all_trucks` (default `true`), `enabled`, `created_at`.
- S2 — `GeofenceTruck`: camiones elegidos cuando `all_trucks` es `false`. Sólo camiones de la misma organización.
- S3 — `GeofenceState`: una fila por zona y camión, con `inside`, `last_recorded_at` y el cambio sin confirmar (`pending_since`, `pending_lat`, `pending_lng`).
- S4 — `GeofenceEvent`: `organization_id`, `geofence_id`, `truck_id`, `kind` (`enter`|`exit`), `occurred_at` (hora medida), `detected_at` (hora en que se confirmó), `lat`, `lng`, `is_alert`. Copia el nombre, el radio y el horario de la zona: el evento se tiene que poder explicar aunque después se edite o se borre.

### Detección

- S5 — Se evalúa cada punto nuevo aceptado por `ingest_points`, así vale igual para HTTP y para el gateway Teltonika. Un punto repetido no se evalúa.
- S6 — El primer punto de un camión en una zona sólo fija si está adentro o afuera. No genera evento.
- S7 — Entra si la distancia al centro es menor o igual a `radius_m`. Sale si supera `radius_m + 50`. Entre ambos valores conserva el estado que tenía.
- S8 — Un cambio se confirma con **dos puntos seguidos**. Si el segundo lo contradice, se descarta. El evento lleva la hora y la posición del primero.
- S9 — Un punto con `recorded_at` igual o anterior a `last_recorded_at` se guarda en el historial, pero no cambia el estado ni genera eventos.
- S10 — Un error al evaluar geocercas no puede hacer perder el punto GPS: corre en su propio savepoint y se registra en el log.
- S11 — Al cambiar el centro o el radio, al volver a habilitar la zona, al volver a incluir un camión o al transferirlo de organización, se borra el estado y se vuelve a S6. Los eventos se conservan.

### Alerta

- S12 — `is_alert` es `true` si el tipo de evento está activado y `occurred_at` cae en el horario. Sin horario, vale todo el día. Desde es inclusivo y hasta es exclusivo.
- S13 — El horario puede cruzar la medianoche (22:00 a 06:00) y se interpreta en `REPORT_TIMEZONE`.
- S14 — Una salida que llega tarde por falta de señal **sigue siendo alerta**. Se muestran las dos horas: «Salió 02:10, informado 02:50».

### API y permisos

- S15 — `GET /geofences`, `POST /geofences`, `PATCH /geofences/{id}`, `DELETE /geofences/{id}`. Leer: cualquier integrante. Modificar: `org_admin`. Una zona ajena responde `404`.
  En la API, `truck_ids` reemplaza a `all_trucks`: `null` es toda la flota y una lista son los elegidos (al menos uno).
- S16 — `GET /geofences/events`: filtros por zona, camión, período y sólo alertas; paginado, del más nuevo al más viejo. Un camión transferido no muestra eventos de la empresa anterior.

### Pantalla

- S17 — Crear una zona marcando el centro en el mapa y ajustando el radio, o copiando la ubicación de un depósito.
- S18 — Ver las zonas en el mapa y una lista de eventos, con las alertas distinguidas por ícono y texto, no sólo por color.

## Casos de prueba

Zona «Base»: radio 200 m, alerta al salir de 22:00 a 06:00. Un punto cada 10 s,
salvo que se indique otra cosa.

| # | Situación | Resultado esperado |
|---|---|---|
| C1 | Primer punto adentro | Estado adentro, sin evento |
| C2 | Primer punto afuera | Estado afuera, sin evento |
| C3 | Sale a las 23:00 con dos puntos a 300 m y 500 m | Una salida con la hora del primero, con alerta |
| C4 | La misma salida a las 10:00 | Una salida, sin alerta |
| C5 | Sale a las 02:00 | Con alerta: el horario cruza la medianoche |
| C6 | Sale a las 22:00:00 y otro día a las 06:00:00 | La primera con alerta, la segunda sin alerta |
| C7 | Adentro, un punto a 900 m y vuelve adentro | Sin evento: salto del GPS |
| C8 | Estacionado toda la noche, oscila entre 190 y 240 m | Sin eventos |
| C9 | Entra con dos puntos a 150 m | Una entrada, sin alerta |
| C10 | Se reenvía el mismo lote | Sin eventos nuevos |
| C11 | Sale a las 02:10 sin señal; a las 02:50 llegan los puntos en orden | Alerta con `occurred_at` 02:10 y `detected_at` 02:50 |
| C12 | Después de un punto de las 03:00 llega uno de las 02:00 | Se guarda en el historial; el estado no cambia |
| C13 | Sale a las 21:59 y sigue afuera a las 23:00 | Una salida, sin alerta |
| C14 | `all_trucks` en `false` y sale un camión no elegido | Sin evento |
| C15 | Zona deshabilitada | Sin eventos |
| C16 | Se agranda el radio con el camión adentro | Se reinicia el estado, sin evento falso |
| C17 | Falla la evaluación de geocercas | El punto GPS queda aceptado y guardado |
| C18 | `member` crea una zona | `403` |
| C19 | `org_admin` lee, edita o borra una zona ajena | `404`, sin cambios |
| C20 | Se elige un camión de otra organización | `404`, no se guarda |
| C21 | Radio de 149 o 5001; una sola hora del horario; horas iguales | `422` |
| C22 | Se borra la zona | Sus eventos siguen legibles, con nombre, radio y horario |
| C23 | El camión pasa a otra organización | La nueva no ve los eventos anteriores |
| C24 | Dos lotes del mismo camión en simultáneo (PostgreSQL real) | Un solo evento |

## Tasks

- T1 ✅ — S1 a S4: modelos y migración `e3b7d9a1c5f2`.
- T2 ✅ — S5 a S14: servicio de detección (`geofence_detection.py`), enganchado en `ingest_points`.
- T3 ✅ — S15, S16: API y permisos (`geofences.py`).
- T4 ✅ — C1 a C23 en `tests/test_geofences.py`. C24 se probó a mano en PostgreSQL y no está en el repo, porque el CI usa SQLite: cuando dos lotes traían a la vez el punto que confirma la salida, sin el bloqueo el evento se duplicaba casi siempre; con él, nunca.
- T5 — Escenario en el simulador: camión que sale de la base de madrugada.
- T6 ✅ — S17, S18: sección `/geocercas` en escritorio y móvil. En la interfaz dice «Marcar como alerta» y no «Avisar»: hasta que exista la notificación, nadie recibe un aviso.

## Decisiones

- D1 — **Tabla propia y no `depots`.** El depósito participa del progreso del viaje; cambiar su radio por seguridad alteraría los viajes.
- D2 — **Tabla propia y no `alerts`.** Esas alertas son de equipos con datos rechazados y exigen un dispositivo y un punto rechazado.
- D3 — **Se calcula en Python, sin PostGIS.** Con menos de 10 camiones y círculos, la distancia que ya existe alcanza. Se revisa si se suman polígonos o cientos de zonas.
- D4 — **Dos puntos y margen de 50 m.** Demora el aviso unos 10 s a cambio de evitar falsas alarmas. Los valores se ajustan con datos del equipo real.

## Límites conocidos

- Si el equipo se apaga, se desconecta o le bloquean la señal dentro de la base, no hay salida que detectar. Eso lo cubre la alerta de «camión sin señal», que hace falta además de esta.
- Un cruce de menos de dos puntos no se registra.
- Si el equipo manda primero los puntos nuevos y después los viejos, las salidas intermedias se pierden por S9. Hay que configurarlo para enviar primero los más viejos y comprobarlo con el equipo real.

## A confirmar con el cliente

1. ¿Qué lugares quiere vigilar y en qué horario?
2. ¿Los fines de semana tienen otro horario? Si es así, se suman días de la semana.
3. ¿Quiere aviso también si a cierta hora el camión todavía no volvió (C13)?
4. ¿Quiénes reciben el aviso?
