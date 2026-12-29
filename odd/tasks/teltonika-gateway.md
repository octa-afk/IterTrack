# Gateway TCP para equipos Teltonika

Objetivo: aceptar posiciones de equipos comerciales **Teltonika FMC125** además
del ESP32, sin cambiar lo que pasa después de la ingesta (alertas por punto
rechazado, progreso automático del viaje, flota en vivo). El motivo del cambio de
hardware es evitar homologar un equipo propio ante ENACOM: el FMC125 llega
certificado, y apuntarlo a nuestro servidor es configuración, no modificación.

Estado: **implementado (T1 a T6); T7 parcial, falta la prueba con el equipo real.**
Rama: `feat/teltonika-gateway`, ya integrada en `develop` y `main`.

**Decisión del usuario (29/12/2026):** por ahora el equipo del camión es el FMC125; la placa propia ESP32 queda
postergada para más adelante, no descartada. `POST /devices/ingest` sigue vigente y es el transporte por defecto
del simulador.
Test runner: `make test` (pytest, SQLite en memoria).

## Contexto

* El ESP32 habla HTTP: `POST /devices/ingest` con `Authorization: Bearer <token>`
  y un lote JSON con `batch_id` + `sequence` por punto.
* El FMC125 habla **TCP binario** (Codec 8 / Codec 8 Extended) y se identifica
  con su **IMEI**, no con un token. No habla HTTP. Por convención usa el puerto
  `5027`.
* Caddy es un proxy HTTP: no sirve para este tráfico sin un plugin de capa 4, que
  no vale la pena sumar.

## Decisión

Un servicio nuevo, `gateway`, con la **misma imagen** que `web` y `worker` y otro
comando (`python -m source.gateway`). Escucha TCP, decodifica Codec 8/8E y llama
**en proceso** a la misma lógica de ingesta que usa el endpoint HTTP, contra la
misma base.

```
FMC125 ──TCP 5027──▶ gateway ──┐
                               ├──▶ postgres
navegador ──HTTPS──▶ caddy ──▶ web
```

Alternativas descartadas:

* **Traccar como intermediario** (decodifica y reenvía por HTTP con
  `forward.url`). Es más rápido para arrancar y soporta más de 200 protocolos,
  pero suma un servidor Java con base propia sólo para traducir un protocolo, y
  la credencial por equipo se pierde en el reenvío. Queda como plan B si el
  proyecto llega a necesitar varias marcas o comandos complejos: ponerlo delante
  no cambia nuestra ingesta.
* **Gateway que hace `POST /devices/ingest`.** Necesitaría el token de cada
  equipo, que no se guarda en claro (sólo el hash SHA-256), o una credencial de
  servicio que puede ingerir por cualquier equipo. Llamar a la función en
  proceso es más simple y no abre esa puerta.

La homologación no se ve afectada por esta decisión: certifica el equipo como
emisor de radio, no el servidor al que reporta. La pondría en riesgo modificar
el hardware o cargarle un firmware que no sea de Teltonika, y nada de esto lo
requiere.

## Protocolo (resumen para implementar)

Todo en big-endian. Referencia: documentación pública de Teltonika «Codec 8» y
«Codec 8 Extended», y el decodificador de Traccar (Apache 2.0) para tramas de
ejemplo.

1. **Saludo.** El equipo manda `uint16 largo` + IMEI en ASCII (15 dígitos). El
   servidor responde un byte: `0x01` acepta, `0x00` rechaza (y cierra).
2. **Paquete AVL.**
   `00000000` (preámbulo) · `uint32 largo del campo de datos` · `codec id`
   (`0x08` u `0x8E`) · `uint8 N` · N registros · `uint8 N` (repetido) ·
   `uint32 CRC-16/IBM` (polinomio `0xA001`, sobre el campo de datos).
3. **Registro.** `uint64 timestamp` (ms desde epoch, UTC) · `uint8 prioridad` ·
   GPS: `int32 lng` y `int32 lat` (× 10⁻⁷), `int16 altitud`, `uint16 rumbo`,
   `uint8 satélites`, `uint16 velocidad` (km/h) · elementos IO.
4. **Elementos IO.** Codec 8 usa ids y contadores de 1 byte; Codec 8E de 2 bytes
   y agrega un grupo de valores de largo variable. Se decodifican todos para no
   desalinear el paquete, aunque por ahora sólo se usan algunos (ver S6).
5. **Respuesta.** `uint32 N` con la cantidad de registros aceptados. Si el
   servidor no responde o responde otro número, el equipo reenvía el paquete:
   de ahí la deduplicación de S4.
6. La conexión queda abierta y el ciclo 2–5 se repite.

Codec 12 (comandos al equipo: inmovilizador, pedir posición) queda **fuera de
alcance** de esta iteración.

## Specs

- **S1 — Ingesta compartida.** Se extrae el cuerpo de `ingest_device_batch`
  (`source/services/devices.py`) a una función de servicio
  `ingest_points(db, device, batch_id, raw_points) -> list[dict]` que no conoce
  HTTP. El endpoint la llama y devuelve lo mismo que hoy; el gateway también. La
  función no hace commit: lo hace cada llamador. Los tests existentes de
  `/devices/ingest` pasan sin cambios.
- **S2 — Transporte por equipo.** Nueva columna `devices.protocol`
  (`'http' | 'teltonika'`, default `'http'`, `CHECK` como en `ck_users_role`).
  El gateway sólo acepta equipos `teltonika`; así un `SIM-<id>` o un ESP32 no se
  puede usar por TCP aunque alguien conozca su identificador. `POST /devices`
  acepta `protocol` opcional; para `teltonika` el `identifier` debe ser un IMEI
  de 15 dígitos (`422` si no). Requiere migración Alembic.
- **S3 — Saludo.** IMEI desconocido, equipo inactivo o con `protocol != 'teltonika'`
  → responde `0x00` y cierra. Si el IMEI corresponde a un equipo revocado o de
  otro protocolo, se registra como alerta del equipo (`problem_type =
  'tcp_rejected'`); un IMEI que no existe sólo se loguea, porque no tiene equipo
  ni organización a la que asignar la alerta.
- **S4 — Deduplicación sin migrar `ingested_points`.** Teltonika no manda
  `batch_id` ni `sequence`. Se derivan del timestamp del registro:
  `batch_id = "tlt:" + fecha UTC (YYYY-MM-DD)` y `sequence = milisegundos desde
  la medianoche UTC` (≤ 86 400 000, entra en el `Integer` actual). Un paquete
  reenviado produce las mismas claves y queda `replayed`, como hoy.
- **S5 — Validación de cada registro.** El registro se convierte al mismo dict
  que valida `DeviceIngestPoint` (`lat`, `long`, `speed`, `heading`,
  `recorded_at` con zona UTC), así que rangos y «no en el futuro» se reutilizan.
  Un registro con `satélites = 0` o lat/lng en `0,0` se rechaza como
  `no_gps_fix` (alerta agrupada por equipo, con la evidencia en `raw_payload`),
  en lugar de dibujar el camión en el golfo de Guinea.
- **S6 — Elementos IO.** Se guardan en `raw_payload` de los rechazos para
  diagnóstico. En esta iteración no se persisten en `ingested_points`. Los ids
  útiles para la próxima (ignición `239`, movimiento `240`, voltaje externo
  `66`) quedan anotados aquí, no en el código.
- **S7 — ACK.** Se responde N cuando el lote quedó commiteado, incluidos los
  registros rechazados por validación o sin asignación: ya quedaron registrados
  como rechazo y reenviarlos no cambia nada. Si falla la base (excepción, no
  rechazo de dominio), no se responde y se cierra la conexión, para que el
  equipo reenvíe.
- **S8 — Paquete malformado.** Preámbulo distinto de cero, largo fuera de rango,
  codec desconocido, N inicial ≠ N final o CRC inválido → se cierra la conexión
  sin ACK. El equipo reintenta; si persiste, queda en el log.
- **S8b — Keepalive.** Un byte `0xFF` suelto (antes del saludo o entre paquetes)
  es un latido del equipo: se ignora, igual que hace Traccar.
- **S9 — Límites.** Configurables en `source/database/config.py` y
  `.env.example`:
  - `GATEWAY_PORT` (default `5027`);
  - `GATEWAY_MAX_PACKET_BYTES` (default 64 KiB; el FMC125 manda paquetes de
    pocos KB);
  - `GATEWAY_IDLE_TIMEOUT_S` (default 300: corta conexiones que no mandan nada,
    incluido quien abre el socket y no saluda);
  - `GATEWAY_MAX_CONNECTIONS` (default 500) y `GATEWAY_MAX_CONNECTIONS_PER_IP`
    (default 20; varios equipos detrás del NAT del operador comparten IP).
- **S10 — Concurrencia.** Servidor `asyncio`. Cada paquete se procesa con su
  propia sesión de SQLAlchemy en un hilo (`asyncio.to_thread`), porque el acceso
  a la base es sincrónico. Un solo proceso alcanza para el volumen esperado.
- **S11 — Despliegue.** Servicio `gateway` en `docker-compose.yml`
  (`RUN_MIGRATIONS=false`, como `worker`), publicando `5027:5027`. Abrir el
  puerto en el firewall de la VM es acción del responsable del deploy
  (AGENTS.md §5.4); el agente sólo lo documenta en `docs/DEPLOYMENT.md`, junto
  con la configuración del equipo (dominio de la demo, puerto, TCP, APN de la
  SIM) en el Configurator de Teltonika.
- **S12 — Simulador.** `scripts/simulate_trucks.py --transport teltonika` emite
  tramas Codec 8E al gateway con el mismo recorrido que hoy, para probar todo
  sin el equipo físico. Por defecto sigue usando HTTP.

## Seguridad

* **El IMEI no es secreto**: está impreso en la etiqueta y el equipo lo manda en
  claro. Las defensas de esta iteración son: sólo IMEIs aprovisionados y de
  protocolo `teltonika`, cada IMEI atado a un camión por su asignación, rechazos
  registrados, y los límites de S9.
* **Sin cifrado** en la primera versión, como la mayoría de las plataformas con
  estos equipos. Siguientes pasos, en orden de esfuerzo: TLS si el firmware del
  FMC125 lo soporta (verificar con el equipo en mano), y a más largo plazo SIM
  con **APN privado**, donde el puerto no queda expuesto a internet.
* Nada de esto cambia el modelo del ESP32: sigue autenticando con token.

## Supuestos (registrados, no confirmados por el usuario)

* Los equipos que se compren son la variante con módulo **Quectel EC21-AU**
  (bandas LTE B1/B2/B3/B4/B5/B7/B8/B28), compatible con los operadores de
  Argentina. La publicación lista los cuatro módulos posibles: confirmar con el
  vendedor.
* El número de homologación ENACOM del modelo se confirma antes de comprar; la
  publicación no lo menciona.
* El ESP32 y el FMC125 conviven: la demo sigue funcionando con el simulador
  HTTP, y un camión puede tener uno u otro (nunca dos a la vez, por el índice
  parcial de `device_assignments`).
* El combustible no se lee en esta iteración: el FMC125 lo obtiene con un
  accesorio (adaptador CAN, dongle OBDII o sensor LLS) que no está en la compra.

## Tasks

- **T1** Extraer `ingest_points` (S1). Tests existentes en verde. Estado: hecho.
- **T2** Columna `devices.protocol` + migración + `POST /devices` (S2), con tests
  de `422` por IMEI inválido. Estado: hecho.
- **T3** Decodificador puro `source/gateway/codec.py` (bytes → registros), sin
  red ni base. Tests con tramas de ejemplo de Codec 8 y 8E, CRC inválido,
  N inconsistente y paquete partido. Estado: hecho; revisado por un juez contra los tests de Traccar (H1 y H2 corregidos).
- **T4** Servidor `source/gateway/server.py` (S3, S4, S5, S7–S10). Tests con un
  socket real en `localhost` contra la base SQLite de los tests. Estado: hecho
  (`source/gateway/server.py`, entrada `python -m source.gateway`). El encoder de
  tramas vive en `codec.py` para que lo reuse el simulador (T5).
- **T5** Modo `--transport teltonika` del simulador (S12). Estado: hecho. Cambiar de
  transporte en un camión ya aprovisionado exige `--force`: revocar es definitivo
  (el identificador es único) y el simulador no lo hace solo.
- **T6** `docker-compose.yml`, `.env.example`, `docs/DEPLOYMENT.md` y
  `AGENTS.md` (S11). Estado: hecho. El servicio va detrás del profile `gateway`:
  publica un puerto, así que no se levanta con un `up` común.
- **T7** Verificación: `make check`, `make test`, simulador contra gateway
  local, y prueba con el equipo real cuando llegue (antes se lo puede apuntar al
  servidor de demo de Traccar para confirmar que reporta). Estado: parcial. `ruff`,
  `mypy` y `pytest` (411 tests) pasan, y el simulador con `--transport teltonika`
  contra el gateway local ingresó 45 puntos sin rechazos ni alertas. Falta la
  prueba con el equipo real.

## Log

**L1 — Pedido del usuario (textual):** «nuestra idea ahora es comenzar a
trabajar con este dispositivo en vez de nuestra esp32. por que? porque nos
ahorra la parte de homologar el dispositivo.» y luego «si, armá el documento de
diseño».
