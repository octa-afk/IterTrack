# ROADMAP — IterTrack

## Visión de producto

IterTrack es una plataforma de rastreo y telemetría satelital GPS para camiones y flotas en tiempo real. El objetivo final es entregar al cliente una **web de seguimiento de flota** con estadísticas logísticas y alertas de seguridad (anti-robo: desvíos de ruta, caída de combustible, etc.).

## Alcance del MVP

- **Escala objetivo:** flotas de **menos de 10 camiones**.
- **Equipo del camión:** por ahora un **Teltonika FMC125** (TCP, Codec 8/8E), para no tener que homologar un equipo propio. La placa propia con **ESP32** queda para más adelante.
- **Comunicación:** HTTP(S), con el gateway TCP como única excepción para el FMC125. Por ahora no se usa MQTT.
- **Panel web:** ya iniciado y en uso (React, `frontend/`); el detalle está en la Fase 3.
- **Datos a registrar (por ahora):** únicamente **ubicación** (latitud/longitud), **velocidad** y **dirección** (rumbo).
- **Qué queremos probar (QI):** poder **ubicar al camión en el mapa**, con un **sistema de autenticación simple**.
- El dashboard avanzado, las estadísticas, las alertas y los permisos por rol quedaron **fuera del MVP** original. Desde entonces se implementaron las organizaciones, los permisos por rol, el panel web y los reportes básicos; las alertas de negocio siguen pendientes (Fase 5).

## Fases

### Fase 1 — Tracking ✅
- API REST con FastAPI, PostgreSQL, SQLAlchemy 2.0, Alembic.
- Registro de camiones, actualización y consulta de ubicación, historial.
- Mapa en vivo (`/map`) con Leaflet + MapLibre (mosaicos de OpenFreeMap).
- Simulador de flota (`scripts/simulate_trucks.py`): cada camión sigue la ruta de su viaje, o su circuito urbano si no tiene.

### Fase 2 — Identidad y acceso ✅
- Auth OAuth2 + JWT — completado.
- **Login y registro en el navegador: completados** (`/` y `/register`). La membresía de usuarios, el alcance por organización y los permisos por rol están implementados.
- **Validación de contraseña en el registro:** mínimo 12 caracteres, al menos una letra y un número (`UserCreate`). Esta política se valida al registrar; el login autentica contra el hash existente y no rechaza cuentas por no cumplirla. Casos cubiertos en `tests/test_auth.py`.
- **Permisos por rol (completado):** `platform_admin`, `org_admin` y `member` con `CHECK CONSTRAINT` en la base y dependencias explícitas por endpoint. El `org_admin` administra solo su organización y un recurso ajeno responde `404`; el `platform_admin` crea organizaciones y es el único que lee dispositivos, alertas y reportes de todas (el mapa y los viajes le muestran sólo la propia). El alta de camión cross-org usa `POST /organizations/{id}/trucks`.
- **Cuenta y equipo (completado):** perfil propio, cambio de contraseña, cierre de sesión en todos los dispositivos, enlace de invitación y gestión de integrantes en `/ajustes`.
- **«Continuar con Google» (completado, opcional):** sólo para cuentas existentes que lo vincularon. Detalle en `odd/tasks/google-login.md`.
- **MCP de sólo lectura (completado, opcional):** una aplicación de IA consulta la flota con permiso de la persona (OAuth 2.1). Uso en `docs/MCP.md`.
- Los camiones nuevos se asignan a la organización del usuario autenticado; los listados se filtran por organización y las operaciones sobre camiones existentes verifican esa pertenencia — implementado.

### Decisiones confirmadas — administración de vehículos
- La empresa instala el hardware GPS y es responsable de registrar y retirar los vehículos; el cliente no crea ni elimina vehículos. Hoy la API es más amplia: un `org_admin` puede dar de alta camiones en su organización (`POST /trucks`).
- Cada integrante autorizado de la empresa tendrá su propia cuenta con permisos de administrador. No se usará una cuenta compartida, para conservar la trazabilidad de quién realizó cada cambio.
- Cada unidad GPS tendrá una credencial propia, separada de las cuentas humanas. Los equipos se instalan por largo tiempo, pero pueden reutilizarse en otro camión; el mecanismo de autenticación (token por equipo en `POST /devices/ingest`; IMEI habilitado en el gateway TCP para el FMC125, que no usa token) y la reasignación (`POST /devices/{id}/reassign`) están implementados.
- Un vehículo se conserva en el sistema y cambia entre activo e inactivo; desactivarlo no elimina su historial de tracking.
- Los usuarios del cliente se darán de alta mediante un código de invitación; no crearán organizaciones ni vehículos por cuenta propia.
- Un vehículo dado de baja queda inactivo y deja de transmitir. El backend debe rechazar nuevas ubicaciones para hacer cumplir ese estado, conservando los datos históricos.
- Estas decisiones están implementadas en su mayoría: el modelo `Truck` tiene estado `active` y `POST /devices/ingest` rechaza los reportes de un camión inactivo. El alta, la activación y la reasignación de organización existen; la última es exclusiva de `platform_admin` porque transferir un activo entre empresas no es decisión del cliente.
- **Invitaciones (implementado):** las organizaciones se crean con `POST /organizations` (`platform_admin`) y cada una tiene un único código rotable en `organizations.invitation_code`. `GET /organizations` lista organizaciones (un `org_admin` ve sólo la suya); `GET /organizations/{id}/invitation` inspecciona el código; `POST /organizations/{id}/invitation/rotate` genera uno nuevo; `DELETE /organizations/{id}/invitation` lo revoca. `POST /auth/register` exige un código activo: uno revocado o vencido responde `400` `"Código de invitación inválido"`. Los códigos existentes sin fecha de expiración siguen vigentes.

### Ciclo de vida y acceso (backend) — completado; falta la prueba con el equipo real
Implementado: estado activo/inactivo del vehículo, alta y cambio de estado restringidos a `org_admin`, usuarios cliente por invitación, historial conservado al desactivar y rechazo de reportes de camiones inactivos. El gateway para el FMC125 está implementado; falta probarlo con un equipo real, incluido el envío de lo guardado sin señal (ver abajo).
- **Límite de intentos (completado):** `POST /auth/login` responde `429` tras 5 fallos por minuto para la misma IP + usuario o 20 por IP, y `POST /auth/register` admite 10 intentos por hora por IP (`LOGIN_MAX_FAILURES_PER_USER`, `LOGIN_MAX_FAILURES_PER_IP`, `REGISTER_MAX_PER_HOUR`). El contador vive en memoria (`source/services/rate_limit.py`): sirve con un solo proceso de uvicorn, que es como se despliega hoy; con varios workers o réplicas habría que moverlo a un almacén compartido.
- **Autenticación GPS (completada):** credencial individual por equipo, independiente del login humano. Token aleatorio mostrado una sola vez y guardado solo como hash SHA-256; asignación a camiones en `device_assignments` con historial; una asignación abierta por equipo y por camión. El ciclo de vida completo ya está expuesto a administradores: `POST /devices` (alta + asignación), `GET /devices`, `POST /devices/{id}/reassign` (cierra y abre asignación), `POST /devices/{id}/token/rotate` y `POST /devices/{id}/revoke`. La ingesta por lotes sigue en `POST /devices/ingest`. `scripts/provision_device.py` continúa funcionando para uso local.
- **Gateway Teltonika (completado; falta la prueba con un equipo real):** servicio TCP para el FMC125 (`python -m source.gateway`, profile `gateway` del compose) que usa la misma lógica de ingesta que el endpoint HTTP. Autentica por IMEI, sin token. El simulador lo prueba con `--transport teltonika`. Detalle en `odd/tasks/teltonika-gateway.md`.
- **Tiempo de medición:** cada punto guarda `recorded_at` (medición) y `received_at` (recepción). La ingesta exige `recorded_at` y valida zona horaria y que no esté en el futuro; con el FMC125 sale de la hora de cada registro del equipo. Las lecturas de `/trucks/{id}/location` y `/trucks/{id}/iter` ordenan por `recorded_at`.
- **Contrato de telemetría v1:** la ingesta por dispositivos acepta `v` omitido o `v=1`, rechaza versiones desconocidas, normaliza timestamps a UTC y transforma `heading=360` a `0`. Se conserva la compatibilidad con los emisores existentes; versiones futuras requerirán una decisión explícita de compatibilidad.
- **Persistencia de telemetría:** se agregaron índices compuestos para historial e ingesta por camión/tiempo/id y `pool_pre_ping` para detectar conexiones inactivas. Trade-off: el índice ocupa espacio adicional, aceptable para priorizar las consultas de último punto e historial del MVP.
- **Salud operativa:** `GET /health` queda público y devuelve únicamente estado; no se agrega una comprobación de base de datos para evitar convertir el endpoint en una dependencia de disponibilidad de PostgreSQL.
- Ningún equipo usa el JWT de una cuenta humana. El FMC125 reporta por TCP sin cifrar: la defensa son los IMEI habilitados y los límites del gateway.
- **Almacenamiento sin conexión:** el servidor ya admite lecturas atrasadas: los reenvíos no se duplican y cada punto se atribuye al camión que tenía el equipo en `recorded_at`. Con el FMC125, guardar y reenviar es tarea del propio equipo, que espera el ACK del gateway; falta comprobarlo con uno real.
- **Placa propia con ESP32 (más adelante):** usaría `POST /devices/ingest` con token sobre HTTPS, validando el certificado en el firmware. Quedan para ese momento el buffer sin conexión con su política de descarte e informar `recorded_at` desde el GPS. El trabajo previo está en la rama `IterTrack-Hardware`.

### Fase 3 — Dashboard web (SPA entregada) ✅
- Frontend web para seguir la flota en tiempo real.
- **SPA React entregada:** React 19 + TypeScript + Vite (`frontend/`), compilada a `frontend/dist` y servida por FastAPI. Rutas `/` (login), `/register` (registro), `/map` (panel con guard de token), `/fleet` (Camiones), `/viajes` (Rutas), `/geocercas`, `/reportes`, `/ajustes` y `/autorizar` (permiso para una aplicación de IA), más vistas propias para móvil. Es instalable como PWA y tiene tema claro y oscuro.
- **Estrategia revisada:** el plan original era vanilla primero y SPA solo al cumplirse ciertos criterios. Se cumplieron (a) rutas propias con varias vistas y (b) estado compartido entre vistas, así que la migración se ejecutó completa y la UI vanilla se retiró. Detalle en `odd/tasks/react-frontend-migration.md`.
- **Estado de los camiones:** el listado y el detalle muestran el estado activo/inactivo del camión (`Inactivo`, punto gris y marcador atenuado) y la información del camión seleccionado: el mapa dibuja sus paradas y la ruta hasta la próxima, y el panel de flota muestra velocidad, chofer, rumbo y gráfico. El campo de combustible existe pero queda vacío: la telemetría todavía no lo informa. La traza del recorrido sobre el mapa se reemplazó por esa ruta. Detalle en `odd/tasks/fase3-dashboard.md`.

### Viajes y destinos tercerizados ✅
- Dadores de carga, depósitos, viajes con chofer y paradas con coordenada; la sección Rutas (`/viajes`) lista los viajes y, para `org_admin`, permite crearlos y editar los abiertos (agregar, reordenar, quitar y ubicar paradas).
- La coordenada es la fuente de verdad: se geocodifica una vez y se guarda en caché; lo que no se encuentra queda `needs_review` para pin manual, sin inventar un centroide.
- Ruta por calles hasta la próxima parada (`GET /trips/{id}/route`, OSRM) y progreso automático del viaje con la telemetría, siempre en orden estricto.
- Pendiente: un geocoder y un servidor de rutas propios para producción (los públicos de Nominatim y OSRM no alcanzan). Detalle en `odd/tasks/destinations.md` y `odd/tasks/trip-progress.md`.

### Fase 4 — Estadísticas logísticas (parcial)
- **Hecho:** sección Reportes (`/reportes`) con km, tiempos en movimiento, detenido y sin datos, velocidades, recorridos, detenciones, posiciones y registros de ingesta, por camión y período de hasta 31 días, con exportación a CSV. Los excesos de velocidad se consultan por la API (`GET /reports/speeding`) y el MCP.
- **Pendiente:** pantalla de excesos de velocidad, consumo estimado (falta el dato de combustible) y comparativas por conductor y entre períodos.

### Fase 5 — Alertas de seguridad
Motor de alertas con reglas configurables por cliente. Ojo con el nombre: las
**alertas de ingesta** (equipo sin asignación, punto inválido) ya existen y son
operativas —ver `GET /alerts`—; lo que falta es este motor de reglas de negocio.
- **Desvío de ruta**: vehículo fuera de corredor planificado (distancia > umbral).
- **Caída de combustible**: descenso anómalo del nivel reportado por el hardware. Con el FMC125 hace falta un accesorio que lea el nivel, y guardar ese dato en la ingesta.
- **Salida/entrada de geocerca**: backend hecho (zonas circulares, eventos y marca de alerta por horario, `/geofences`) y pantalla en `/geocercas`; falta la notificación. Detalle en `odd/tasks/geocercas.md`.
- **Parada prolongada** en zona no autorizada.
- **Exceso de velocidad**: el umbral por organización existe (`speed_limit_kmh`) y el mapa marca en alerta al camión que lo supera; `GET /reports/speeding` los calcula al pedirlos; faltan el evento guardado y la notificación.
- Notificaciones: email / webhook / push (a definir).

### Fase 6 — Demo pública y despliegue ✅
- Dockerfile multi-stage (Node compila la SPA, Python corre la app) con entrypoint idempotente.
- `docker-compose` con Caddy (TLS), `web`, `worker` (flota simulada, profile `demo`), `gateway` (TCP de Teltonika, profile `gateway`) y Postgres en volumen nombrado.
- Dos imágenes publicadas en GHCR, el producto (`itertrack`) y la demo (`itertrack-demo`); despliegue en una VM de Azure for Students.
- Simulador sólo en modo dispositivo: emite por `POST /devices/ingest` (o por el gateway, con `--transport teltonika`) y saltea los camiones ocupados por hardware real. Un circuito por camión y recorrido limpio al arrancar.
- Botón de acceso demo en el login, reset automático cada 24 h (cron en el host) y dominio definitivo (`itertrack-demo.duckdns.org` con TLS de Caddy): completados.
- Alertas de ingesta agrupadas con cierre manual (`/alerts`): completadas.
- Runbook: `docs/DEPLOYMENT.md`.

## Definiciones a validar con el cliente
- Qué cuenta exactamente como "desvío" (km fuera de ruta, tiempo, destino).
- Umbral de "nafta baja / caída" (nivel absoluto vs. caída brusca).
- Frecuencia de reporte esperada de los dispositivos GPS.
- Si las invitaciones necesitan múltiples códigos simultáneos por organización o auditoría por código; hoy hay un único código rotable por organización.

## Principios
- Todo dato de ubicación es **sensible**: proteger con auth, no exponer endpoints públicos de escritura.
- Las alertas deben ser explicables (por qué disparó, qué dato lo provocó).
