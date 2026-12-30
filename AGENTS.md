# AGENTS.md - Guía e Instrucciones para Agentes de Inteligencia Artificial

Este documento define el contexto, las reglas arquitectónicas, los estándares de código y las restricciones de seguridad que **todo agente de IA** (Antigravity, Claude Code, Cursor, Copilot, etc.) debe seguir estrictamente al interactuar con el repositorio **IterTrack**.

---

## 1. Visión General del Proyecto

* **Nombre:** IterTrack
* **Propósito:** Plataforma de rastreo y telemetría satelital GPS para camiones y flotas en tiempo real.
* **Componentes Principales:**
  1. **Backend:** API REST construida con **FastAPI** (`source/`).
  2. **Persistencia:** Base de datos relacional **PostgreSQL** administrada mediante **SQLAlchemy 2.0** y **Alembic** (`source/models/`, `alembic/`).
  3. **Autenticación:** Sistema **OAuth2 + JWT** con hashing bcrypt (`source/services/auth.py`, `source/models/user.py`, `source/schemas/auth.py`). Dependencias: `PyJWT`, `passlib[bcrypt]`.
  4. **Visualización / Frontend:** SPA en **React 19 + TypeScript + Vite** (`frontend/`), compilada a `frontend/dist` y servida por FastAPI; mapa en tiempo real con **Leaflet + MapLibre** (OpenFreeMap). Del **camión seleccionado** el mapa dibuja las paradas de su viaje abierto (pines numerados) y la ruta por calles hasta **la próxima parada**: la geometría de `GET /trips/{id}/route` llega sólo hasta la primera parada pendiente con coordenada; sin proveedor de ruteo queda una recta punteada, y sin viaje abierto (`409`) no hay nada que dibujar. Ese dibujo vive en el efecto de `selectedId` y sus capas se destruyen al cambiar de selección, para que nunca haya dos camiones dibujados a la vez. El detalle del camión seleccionado es una tarjeta (`TruckDetail`) **debajo del listado** de flota (`FleetList`), en la misma columna, con velocidad, combustible, chofer, rumbo, próxima parada y gráfico. Sobre el mapa flotan la pastilla «Mapa en vivo» (con el logo de IterTrack sólo si el lateral está plegado) y el panel de flota. Rutas `/`, `/register`, `/map`, `/fleet`, `/viajes`, `/geocercas`, `/reportes`, `/ajustes` y `/autorizar`.
  5. **Simulador:** `scripts/simulate_trucks.py` recorre **un circuito urbano real por camión** (`scripts/cordoba_route*.json`, asignados por índice en `ROUTE_FILES`; los trazados se piden a OSRM con `scripts/generate_demo_routes.py`, una herramienta de mantenimiento que no corre en el arranque). Aprovisiona un dispositivo simulado por camión y emite por `POST /devices/ingest` (por defecto) o, con `--transport teltonika`, por TCP al gateway como un FMC125. Saltea los camiones ocupados por un dispositivo que no creó (`SIMULATED_DEVICE_PREFIX`, o el IMEI sintético en Teltonika): el hardware real siempre gana y `--force` lo revoca. Cambiar de transporte en un camión ya aprovisionado también exige `--force`. Cada corrida borra el historial de sus propios camiones (`--keep-history` lo conserva). **El camión va por donde el mapa dibuja**: conduce la geometría de `GET /trips/{id}/route` (sin proveedor de ruteo, la recta hasta la parada) y antes de cada punto revisa que el viaje siga igual; si la parada se entregó al pasar cerca, el viaje se reinició o lo reemplazó otro, pide la ruta nueva en vez de terminar la vieja. Al llegar a la última parada vuelve por el último tramo hasta entregarla y, con el viaje cerrado, **reabre el último terminado** (`POST /trips/{id}/reset`): sin reabrirlo, el mapa se queda sin ruta aunque el camión siga reportando. Si la API o el ruteo fallan, espera en el lugar (5 s → 60 s) en vez de improvisar un recorrido, y ante un `401` renueva el JWT de admin (dura 60 min; sin renovarlo, a la hora dejaba de seguir los viajes). El circuito fijo es sólo para un camión sin viaje, y arranca en su punto más cercano. **Escenarios** (`--scenario`, `scripts/simulation_scenarios.py`; por defecto `normal`, que no cambia nada): `exceso` (supera la velocidad máxima de la organización), `detencion` (3 min con velocidad 0), `sin-senal` (calla `stale_after_min` + 2 min, sigue andando y después manda lo guardado en lotes de hasta 100 con su `recorded_at`; si llega a la parada, espera ahí sin pedir otra ruta), `datos-invalidos` (intercala puntos con latitud fuera de rango) y `mixto` (los reparte entre los camiones, o los rota si son menos). `--scenario-scale` multiplica las duraciones; por debajo de los umbrales reales el efecto no se ve. No hay escenario de combustible: la telemetría no lo informa.
  6. **Hardware:** por ahora el equipo del camión es un **Teltonika FMC125**, que habla TCP (Codec 8/8E) con `source/gateway/` (ver 4.8). La placa propia con **ESP32** (LilyGO T-A7670SA, Arduino IDE) queda para más adelante; su trabajo se conserva en la rama `origin/IterTrack-Hardware`.
     * **Protocolos:** por ahora **no se usa MQTT**. Todo va por HTTP(S), salvo el FMC125, que entra por TCP al gateway. No agregues un broker ni dependencias MQTT sin que el usuario lo pida.
  7. **Dispositivos GPS e ingesta:** el hardware no usa credenciales humanas. Cada equipo se aprovisiona por camión. Los Teltonika se identifican por IMEI ante el gateway TCP; los HTTP emiten por `POST /devices/ingest` con un token que se muestra una sola vez (se guarda solo su hash SHA-256). Los puntos rechazados no se descartan en silencio: se agrupan en **alertas** por `(dispositivo, tipo de problema)` con su evidencia, y una alerta cerrada que reincide abre otra enlazada. Detalle en la sección 4.8.
  8. **Destinos y viajes tercerizados:** `chargers` (dador de carga), `trips` (envío con fecha y chofer), `trip_stops` (paradas con coordenada) y `depots`. La coordenada es la fuente de verdad y la dirección es texto para mostrar, resuelta una vez por caché; lo que el geocoder no encuentra queda `needs_review` para pin manual, nunca con un centroide inventado. El progreso del viaje avanza solo con la telemetría, en orden estricto. Detalle en la sección 4.10.
  9. **Reportes y MCP:** `/reports` calcula recorridos, detenciones y excesos de velocidad sobre lo ya ingerido (sección 4.11) y un MCP remoto de sólo lectura, apagado por defecto, permite consultar la flota desde una aplicación de IA (sección 4.12).

---

## 2. Entorno de Ejecución y Dependencias

* **Ruta del Entorno Virtual:** `env/` en la raíz del repositorio (relativa, nunca absoluta: el mismo documento tiene que servir en cualquier máquina).
* **Binarios que DEBES usar para ejecutar comandos:**
  * Python: `env/bin/python`
  * Uvicorn: `env/bin/uvicorn`
  * Alembic: `env/bin/alembic`
  * Pip: `env/bin/pip`
* **Regla:** Nunca asumas que las dependencias están en el Python global del sistema. Ejecuta siempre a través de `env/bin/...` o activando el entorno (`source env/bin/activate`).
* **Actualización de dependencias:** Si agregas una biblioteca, agrégala tanto al código como a `requirements.txt`.

---

## 3. Ramas y Flujo de Trabajo Git

* `main`: Rama de producción / código estable.
* `develop`: Rama activa de desarrollo e integración (backend HTTP, base de datos, esquemas y frontend).
* `IterTrack-Hardware`: Rama de la placa propia con ESP32 (LilyGO T-A7670SA, Arduino IDE), postergada: por ahora se usa un Teltonika FMC125. Guarda datasheets, planificación y primeras pruebas.

### Mensajes de commit

* **Siempre en español.** El prefijo conventional (`feat`, `fix`, `docs`, `refactor`, `chore`, `test`) queda en inglés porque lo consume el tooling; la descripción va en español neutro y en modo imperativo: `fix(simulador): renovar el JWT de admin antes de recuperar un dispositivo`.
* Un commit por unidad de trabajo revisable: el código con sus tests y su documentación juntos.

---

## 4. Estándares de Arquitectura y Separación de Capas

El backend en `source/` sigue una separación estricta de responsabilidades:

1. **Modelos ORM (`source/models/`):**
   * Usan la sintaxis moderna de **SQLAlchemy 2.0** (`Mapped[T] = mapped_column(...)`).
   * Todos los modelos deben heredar de `Base` (`source.database.database`).
   * No mezclar lógica de serialización HTTP dentro de los modelos ORM.

2. **Esquemas de Validación (`source/schemas/`):**
   * Definidos con **Pydantic v2** (`BaseModel`).
   * Utilizados para validación de entrada en requests y formateo de respuestas JSON.
   * Deben incluir validación estricta (ej. límites geográficos para latitud/longitud con `Field(..., ge=..., le=...)`).

3. **Capa de Base de Datos (`source/database/`):**
   * `config.py`: Manejo centralizado de variables de entorno mediante `pydantic_settings.BaseSettings`.
   * `database.py`: Definición de `engine`, `SessionLocal`, `Base` y la función generadora `get_db()`.
   * Inyección de dependencia obligatoria en endpoints: `db: Session = Depends(get_db)`.

4. **Controladores / Servicios (`source/services/`):**
   * Agrupados en `APIRouter` con prefijos y etiquetas claras (`tags=["trucks"]`, `tags=["auth"]`).
   * Los endpoints deben responder con los códigos de estado HTTP semánticos correspondientes (`200`, `201`, `400`, `401`, `404`, etc.) usando `raise HTTPException(...)` en lugar de devolver diccionarios con `"error": ...` y estado `200 OK`.

5. **Autenticación (`source/services/auth.py`):**
   * Implementada con **OAuth2 Password Flow + JWT**.
   * Las utilidades (hashing bcrypt, creación/verificación de tokens, `get_current_user`) y los endpoints (`/auth/register`, `/auth/login`, `/auth/me`) conviven en el mismo archivo para mantener la simplicidad.
   * La configuración JWT se centraliza en `source/database/config.py` mediante variables de entorno: `SECRET_KEY`, `JWT_ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES`.
   * Para proteger un endpoint de otro servicio, importar la dependencia: `from source.services.auth import get_current_user`.
   * Las contraseñas nunca se almacenan en texto plano — se hashean con bcrypt antes de persistir en la tabla `users`.
   * El `response_model=UserResponse` en endpoints garantiza que `hashed_password` nunca se expone en respuestas JSON.
   * **Perfil propio:** `PATCH /auth/me` edita sólo `full_name` y `email` (un email ajeno responde `400`; `username` y `role` no se editan porque el primero va en el `sub` del JWT). `POST /auth/me/password` exige la contraseña actual (`400` si no coincide, para que el cliente no lo confunda con una sesión vencida) y comparte los topes del login por usuario. La cuenta pública de la demo responde `403` en ambos. Cambiar la contraseña invalida todos los tokens ya emitidos y devuelve uno nuevo para el dispositivo que la cambió, igual que `POST /auth/me/sessions/revoke` (ver abajo). `GET /auth/me` incluye `organization_id`. En la SPA viven en `/ajustes` (`ProfileForms`, compartido entre escritorio y móvil). Los selectores de camión y de dador (`Select` con `buscar`) filtran escribiendo. El cambio de contraseña no queda desplegado: un botón abre un `<dialog>` modal, con sus errores adentro.
   * **Cerrar sesión en todos los dispositivos:** los JWT llevan el claim `ver` con `users.token_version` (entero, 0 por defecto). `get_current_user` responde `401` si la versión del token no coincide con la del usuario; un token emitido antes de la migración, sin claim, vale como versión 0. `POST /auth/me/sessions/revoke` (autenticado; `403` para la cuenta demo; 5 por hora por usuario, `429` con `Retry-After`) sube la versión y devuelve un token nuevo: el dispositivo que lo pide sigue con sesión y los demás quedan afuera. No afecta a otros usuarios. En la SPA es la tarjeta «Sesiones» de `/ajustes` (`SessionsSection`, con `ConfirmDialog`), que guarda el token nuevo en `itertrack_token`.
   * **Límite de intentos (`source/services/rate_limit.py`):** `POST /auth/login` responde `429` con `Retry-After` tras 5 fallos por minuto por IP + usuario o 20 por IP, antes de gastar bcrypt; sólo cuentan los fallos, para no trabar la cuenta demo compartida. Un usuario deshabilitado con la contraseña correcta recibe `403` «Usuario deshabilitado» y no obtiene token (con la contraseña errada sigue siendo `401`). `POST /auth/register` admite 10 intentos por hora por IP. Los contadores viven en memoria: exige un solo proceso de uvicorn, y `--proxy-headers` en el entrypoint para ver la IP real detrás de Caddy.
   * `POST /auth/register` exige un `invitation_code` de una organización con invitación activa (no revocada ni vencida); ya **no** crea organizaciones. El campo `org_name` fue retirado de `UserCreate`.
   * **«Continuar con Google» (`source/services/google_login.py`, diseño en `odd/tasks/google-login.md`):** entra sólo a cuentas existentes. Apagado salvo que `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` y `GOOGLE_PUBLIC_URL` estén las tres (con alguna sola la app no arranca): `/auth/google/*` responde `404` y `/config` informa `google.enabled`. **La identidad es `users.google_sub`, nunca el email**, porque IterTrack no los verifica; `google_email` es sólo para mostrar y ninguna respuesta de usuarios o integrantes incluye ninguno de los dos. Vincular exige sesión y contraseña actual (mismo tope que cambiarla; la cuenta demo no puede) y cambiar la contraseña no desvincula. El flujo viaja en dos cookies `HttpOnly` firmadas con `aud` propio y el JWT de sesión nunca va en una URL: la página lo pide con `POST /auth/google/session`. Las direcciones de Google son constantes del módulo, no configuración. En la SPA: botón de marca (`GoogleButton`, con el logo oficial) en el login y tarjeta «Google» de `/ajustes` (`GoogleSection`).

6. **Organizaciones e invitaciones (`source/services/organizations.py`):**
   * `User.role` tiene tres valores con alcance explícito y un `CHECK CONSTRAINT` (`ck_users_role`) que rechaza cualquier otro: `platform_admin` (dueño de la plataforma), `org_admin` (administrador de una organización) y `member` (lectura). Las dependencias `require_platform_admin`, `require_org_admin` y `require_org_admin_or_platform` nombran el alcance que exige cada endpoint.
   * `POST /organizations` exige `platform_admin`. `GET /organizations` devuelve solo la propia para `org_admin`. `GET /organizations/{id}/invitation` admite `org_admin` y `platform_admin` (que lee el código de cualquiera para entregarlo en el alta); rotarlo (`POST /organizations/{id}/invitation/rotate`) y revocarlo (`DELETE /organizations/{id}/invitation`) exigen `org_admin`. Los tres responden `404` a un `org_admin` sobre una organización ajena para no filtrar su existencia.
   * El alta de camión para un cliente `org_admin` es `POST /trucks` (siempre en su organización). Sólo la patente es obligatoria: el `id` lo asigna la base y se acepta explícito únicamente por compatibilidad (el seed y el simulador fijan los suyos); la respuesta devuelve el camión con su `id`. El alta en nombre de otra organización es `POST /organizations/{id}/trucks` y exige `platform_admin`; `PATCH /trucks/{id}/organization` (transferir un camión entre empresas) también es exclusivo de `platform_admin`.
   * Cada organización tiene **un único código rotable** en `organizations.invitation_code`. La vigencia se calcula con `Organization.invitation_active`: revocada (`invitation_revoked_at`) o vencida (`invitation_expires_at`) deja de servir.
   * Rotar genera un código nuevo y limpia la revocación; revocar conserva el código pero lo invalida. Los códigos sin fecha de expiración nunca vencen.
   * **Ajustes de la organización:** `organizations.speed_limit_kmh` es la velocidad máxima de la flota (entero, 20 a 160, por defecto 90; `ck_organizations_speed_limit`; el valor por defecto vive en `DEFAULT_SPEED_LIMIT_KMH` de `source/models/organization.py`). `GET /organizations/{id}/settings` la lee cualquier integrante de la organización (`platform_admin`, la de cualquiera) y `PATCH /organizations/{id}/settings` (campos extra, `null` o fuera de rango responden `422`) exige `org_admin`; sobre una organización ajena ambos responden `404`. En la SPA se edita en `/ajustes` (`SpeedLimitSection`, sólo `org_admin`), junto al depósito (ver 4.10).
   * **Estados de la flota:** `organizations.stale_after_min` (minutos sin reportar para marcar «sin señal»; 2 a 120, por defecto 10; `ck_organizations_stale_after`) e `idle_below_kmh` (debajo de esta velocidad el camión está detenido; 1 a 20, por defecto 3; `ck_organizations_idle_below`); los defaults viven en `source/models/organization.py`. Salen en `GET`/`PATCH /organizations/{id}/settings` junto a la velocidad máxima: el `PATCH` acepta cualquier subconjunto no vacío (cuerpo vacío, `null`, campos extra o fuera de rango responden `422`). `/trucks/live` sólo lista camiones de la organización del usuario y usa los de ella; los reportes los toman de la organización de **cada camión** (una sola consulta de organizaciones, sin N+1), así que `platform_admin` no los mezcla. En la SPA es la tarjeta «Estados de la flota» de `/ajustes` (`StatusRulesSection`, sólo `org_admin`, con «Restaurar valores por defecto»); `DashboardProvider` guarda `statusRules` y, tras guardar, vuelve a leer la flota en vivo.
   * **Integrantes:** `GET /organizations/{id}/members` y `PATCH /organizations/{id}/members/{user_id}` (`role`: `org_admin` o `member`; `disabled`; campos extra o `null` responden `422`) exigen `org_admin` y responden `404` sobre una organización o un usuario ajenos. Las cuentas `platform_admin` no se listan ni se pueden modificar (`404`). Nadie se modifica a sí mismo (`400`), así la organización nunca queda sin administrador, y con la demo activa la cuenta pública responde `403`. Deshabilitar corta también los tokens ya emitidos (`get_current_user` responde `403`).
   * En la SPA es la sección «Equipo» de `/ajustes` (`TeamSection`, compartido entre escritorio y móvil, visible sólo para `org_admin`): tarjeta «Invitar» con el enlace `/register?code=<código>` (un enlace nuevo vence en 7 días y `RegisterPage` precarga el código) y tarjeta «Integrantes».

7. **Frontend React (`frontend/`):**
   * La UI es una SPA de **React 19 + TypeScript + Vite** en `frontend/`; se compila a `frontend/dist` con `npm --prefix frontend run build` (o `make frontend`).
   * `source/main.py` sirve ese build: `GET /`, `GET /register`, `GET /map`, `GET /fleet`, `GET /viajes`, `GET /reportes`, `GET /ajustes` y `GET /autorizar` (permiso para una aplicación MCP) devuelven `frontend/dist/index.html` (React Router resuelve la ruta) y `/assets/*` monta los archivos hasheados con `StaticFiles`. Si el build no existe, esos endpoints responden `503` con el comando para generarlo.
   * Aparte de los de la PWA (abajo), el único asset estático es `source/static/isologo.png`, servido en `/favicon.ico` con `include_in_schema=False`. El ícono es «bloque»: `index.html` enlaza `frontend/src/assets/brand/bloque/favicon.svg`; `isologo.png` y los PNG de `source/static/icons/` son el mismo dibujo, así que se actualizan juntos. El MCP declara `icon-192.png` e `icon-512.png` como su ícono.
   * La web es instalable como PWA sin service worker: `source/static/manifest.webmanifest` (`name`/`short_name` IterTrack, `lang` es, `id` y `start_url` `/map`, `scope` `/`, `display` standalone, `theme_color` `#ffffff` y `background_color` `#dfe8f6`) y los PNG en `source/static/icons/` (192, 512, maskable 512 con zona segura y `apple-touch-icon` 180) se sirven con rutas propias (`/manifest.webmanifest`, `/icons/{filename}` y `/apple-touch-icon.png`, todas `include_in_schema=False`). `index.html` enlaza el manifest y el apple-touch-icon, declara `theme-color` y los metas de iOS para pantalla completa; `vite.config.ts` proxya esas rutas en desarrollo. En el teléfono, la barra de estado sigue a la pantalla y al tema (`useBarraSistema`, colores en `lib/barraSistema.ts`); la de navegación usa el `theme_color` del manifiesto, que es uno solo y no cambia con el tema. En la app instalada (`display-mode: standalone`) un degradado funde la barra de estado con el mapa (`--m-barra`).
   * **Assets de imagen del frontend:** van en `frontend/src/assets/` y se importan (`import truckWebp from '../assets/truck.webp'`) para que Vite los emita con hash en `frontend/dist/assets/`. **Nunca** en `frontend/public/`: el build los deja en la raíz del sitio (`/truck.webp`), que FastAPI no sirve, y en producción el `<img>` queda roto con un `404`. El `tests/test_static_css.py` verifica que el marcador se emita bajo `assets/` y que no quede ninguna referencia a la raíz.
   * **Secciones autenticadas:** `App.tsx` monta `DashboardLayout` (`Sidebar` + `DashboardProvider`) como layout de ruta y cada sección es un `<Outlet>` que monta su propio contenedor. No hay barra superior: el contador de alertas y el avatar del perfil viven en el lateral, y la columna de flota y las secciones arrancan a 16 px del borde de arriba. El buscador de flota (`FleetSearch`, `filters.q`) vive donde se ve la flota: arriba del panel derecho del mapa y en la tabla de Camiones; filtra la lista y los marcadores a la vez. El botón que oculta el lateral va a la izquierda del logo y, con el lateral plegado, queda un botón flotante (`.side-reopen`) en el mismo punto (`--nav-x`, `--nav-y`) para reabrirlo, así el ícono no salta; la pastilla del mapa se alinea con `--nav-y` y las secciones se corren a la derecha para no quedar debajo. El provider vive en el layout, no en la página: cambiar de sección no reinicia el polling ni pierde la selección. El mapa también vive en el layout y se oculta con `.mapbox-off` (`visibility:hidden`): montarlo en la página del panel lo recreaba en cada visita, con Leaflet + MapLibre nuevos y el estilo de OpenFreeMap pedido de nuevo. Las secciones sin mapa llevan `.app-section` y, de fondo, el último encuadre del mapa desenfocado (`FondoMapa`): una captura estática que se toma al salir del panel (`lib/fondoMapa.ts`), con `assets/fondo-mapa.webp` de respaldo; no es el mapa en vivo. La sección Camiones vive en `/fleet` porque `GET /trucks` ya es el endpoint JSON; `Rutas` vive en `/viajes` y `Reportes` en `/reportes` (`GET /reports` es la API); `Ajustes` vive en `/ajustes`. El shell móvil comparte la lógica de Rutas con escritorio (`state/useTrips.ts`): lista, detalle en `/viajes?viaje=<id>`, alta en `/viajes?nuevo=1` (o `?camion=<id>`) con dador, camión, destino y salida; `member` ve solo lectura. En escritorio y móvil, si el camión elegido ya tiene un viaje abierto, el formulario no lo cancela: agrega la parada al final de ese viaje, y las paradas pendientes se reordenan con flechas en la línea de paradas. En escritorio y móvil, esa línea ofrece además «Quitar» en las paradas pendientes y «Ubicar» en las que quedaron sin coordenada (ver 4.10). El shell móvil (`mobile/`) tiene las mismas secciones: Reportes (`MobileReportsPage`, una tarjeta por fila, de a 100) comparte estado y columnas con escritorio en `state/useReports.tsx`; el detalle del camión muestra las paradas del viaje abierto y «Agregar ruta»; Camiones tiene búsqueda, «Solo alertas» y los mismos órdenes que el panel.
   * **Tema claro/oscuro:** `lib/tema.ts` guarda la elección en `localStorage` (`itertrack_tema`; sin elección arranca en claro) y la publica siempre en `<html data-theme="light|dark">`, antes de montar React. **Todo el CSS de tema cuelga de ese atributo**: ninguna hoja propia usa `@media (prefers-color-scheme)` (un test lo verifica). El dashboard oscuro vive en `styles/dark.css`, el último de la cascada; login y registro anidan su paleta bajo `:root[data-theme='dark']`. En escritorio el botón (`ThemeToggle`) está en el lateral; en móvil se elige en `/ajustes`, tarjeta «Apariencia». El mapa oscuro es el mismo estilo claro de OpenFreeMap repintado capa por capa con `aplicarPaletaOscura` (`lib/paletaOscura.ts`), sin `filter`; al cambiar de tema se recarga el estilo y la ruta pasa a su par de azules para oscuro (`MapView`).
   * **Estados y avisos:** el estado de un camión o de un viaje se dibuja con `StateIcon` (`components/StateIcon.tsx`): ícono de color sin fondo y la palabra en la tinta de la pantalla. Los avisos de Rutas son neutros y se distinguen por el ícono. No usar píldoras ni fondos teñidos del mismo tono que el texto; los colores viven en `.st-ico` (`styles/base.css`). Excepción: en la línea de paradas móvil (`StopTimeline` con `movil`), por decisión del usuario sí se usan badges de estado y distancia.
   * **Superficies en móvil:** opacas, con dos excepciones de prueba. La primera: en el mapa (`/map`, `MobileMapPage`) el buscador y la hoja de la flota usan la receta de cristal de [`docs/CRISTAL.md`](./docs/CRISTAL.md), colgada del atributo `data-cristal` de la sección (quitarlo la revierte); la decisión final de adoptarla, ampliarla o retirarla es del usuario. Segunda excepción acotada: el riel segmentado (`Segmentos`, clase `.m-chips`, en Camiones y Reportes) lleva `data-cristal` y su opción elegida es una píldora de cristal (receta de `docs/CRISTAL.md`, tokens `--cg-*` compartidos) sobre una pista neutra `--rc-pista`, con texto en tinta fuerte y sin cambio de ancho; quitar el atributo en `Segmentos.tsx` la revierte, y con transparencia reducida o contraste alto la píldora pasa a opaco. El resto, con la menor transparencia posible, por visibilidad. Barra superior, buscador de Camiones, botones flotantes, menú, desplegables, tarjetas y filtros son opacos y planos, sin `backdrop-filter`: `--m-plano` (relleno), `--m-fill` (campos y botones neutros), `--m-line`, `--m-shadow-card` y `--m-shadow-flota` en `styles/mobile.css` (oscuros en `styles/dark.css`). Fuera de esas excepciones, el desenfoque queda **sólo** detrás de las ventanas que piden atención (`.dialogo-fondo`, `.clave-dialogo` y `.ubicar-dialogo`): atrás se desenfoca y atenúa, el diálogo es opaco y, en las de confirmación, el foco empieza en «Cancelar»; con transparencia reducida o contraste alto no hay desenfoque. El fondo de las pantallas sin mapa (`--m-wash`) es un degradé casi plano. Los filtros de una opción entre varias usan el riel `Segmentos`. Los botones usan los colores de su equivalente de escritorio y son píldora.
   * **Móvil, interacción:** «Atrás» de Android cierra la capa de arriba (menú, desplegables, fecha, ventanas, menús de fila, sugerencias, flota) con `useCerrarConAtras` (`lib/useCerrarConAtras.ts`): usar ese hook en toda capa nueva y hacer `preventDefault` en su manejo de Esc. Con el dedo no se pintan aros de foco; con teclado sí (`lib/modalidad.ts`). El movimiento vive en `styles/motion.css` (entradas y toque, sin movimiento con `prefers-reduced-motion`). Las áreas táctiles miden 44 px, también en los portales compartidos (`body:has(.m-app)`). Sin datos de flota o de viajes se distingue cargando, error y vacío (`fleetError`, `cargaFallida`).
   * **Flota en vivo:** el mapa lee la flota con `GET /trucks/live` (`source/services/tracking.py`): un pedido con cada camión y su último punto medido, más la velocidad y el rumbo que informó el equipo y el estado (`move`/`idle`/`stop`/`alert`) calculado en el servidor; `alert` es superar la velocidad máxima de la organización del usuario. El `DashboardProvider` carga ese límite (`speedLimit` en el contexto, 90 si la carga falla) para la línea del gráfico y lo actualiza al guardarlo en Ajustes, sin recargar. El cliente no reconstruye esos datos comparando posiciones (`aplicarEstado` en `lib/trucks.ts`) y devuelve el mismo objeto si el camión no cambió.
   * **Ruta durante el zoom:** Leaflet estira los trazos hasta que el zoom termina. La ruta se dibuja con `crearTrazoRuta` (`lib/trazoRuta.ts`), que la vuelve a proyectar en cada cuadro del pellizco y compensa el grosor en la animación de la rueda. Una línea nueva sobre el mapa va con ese dibujante en `renderer`.
   * **Polling:** todo pasa por `iniciarPolling` (`state/polling.ts`): nunca hay dos pedidos del mismo recurso a la vez, no consulta con la pestaña oculta y al volver consulta en el acto. No agregar `setInterval` sueltos. El viaje abierto y la ruta del camión seleccionado viven en `state/seguimientoViaje.ts`: un seguimiento por camión, compartido por el mapa y el panel (`useNextStop`), que existe mientras alguien lo mire. La ruta se pide al cambiar el viaje, la próxima parada o las ya recorridas (sumar o reordenar las de atrás no la vuelve a pedir), o cuando el mapa avisa que el camión se alejó más de 120 m (`solicitarRuta`); tras un fallo del proveedor espera 15 s.
   * El login es client-side: `LoginPage` envía usuario/contraseña a `POST /auth/login` como `application/x-www-form-urlencoded`, guarda el `access_token` en `localStorage` (clave `itertrack_token`) y navega a `/map`, o vuelve a `/autorizar` si llegó desde ahí (`?volver=`, validado en `lib/redireccion.ts`). Es una columna centrada con el logotipo (`BrandLogo`), estilos propios en `styles/login.css` (clases `lg-*`) y tema Día/Noche según la elección guardada. El botón de demo y el de «Continuar con Google» aparecen sólo si `GET /config` los habilita; el enlace a `/register` se muestra siempre. El registro conserva `styles/auth.css`.
   * El registro es client-side: `RegisterPage` pide nombre completo/usuario/email/contraseña **y el código de invitación** y los envía a `POST /auth/register` como JSON; ante un `201` hace login automático, guarda el token y navega a `/map`. Muestra el `detail` de la API como texto (nunca `innerHTML`).
   * La protección de `/map` es client-side: `DashboardProvider` valida el token contra `GET /auth/me` al montar; sin token, o si esa consulta falla por cualquier motivo (no sólo `401`), limpia el storage y redirige a `/`.
   * En desarrollo, Vite (`:5173`) proxya `/auth`, `/trucks`, `/devices`, `/trips`, `/reports`, `/chargers`, `/depots`, `/organizations`, `/oauth`, `/mcp`, `/.well-known` y `/health` a `http://localhost:8000` (ver `frontend/vite.config.ts`). En producción se sirve el build desde FastAPI.
   * `frontend/dist` está en `.gitignore`: no se commitea el build.

8. **Dispositivos GPS (`source/services/devices.py`, `source/schemas/device.py`):**
   * La autenticación del hardware es independiente del login humano: `Authorization: Bearer <token>` contra `POST /devices/ingest`. El token se muestra una sola vez y se guarda solo como hash SHA-256.
   * Administración: `GET /devices` y `POST /devices` (`identifier`, `truck_id`, `protocol`: `http` por defecto o `teltonika`, que exige un IMEI de 15 dígitos), para `org_admin` (sólo su organización) o `platform_admin`; y, sólo para `org_admin`, `POST /devices/{id}/reassign`, `POST /devices/{id}/token/rotate`, `POST /devices/{id}/revoke`.
   * Invariantes: una asignación abierta por equipo y por camión (índices parciales en `device_assignments`); rotar el token invalida el anterior al instante; revocar desactiva el equipo y cierra su asignación para liberar el camión.
   * `source/services/devices.py` expone errores de dominio (`DeviceError`, `DeviceNotFoundError`) que los endpoints traducen a `400`/`404`; `scripts/provision_device.py` los imprime como texto.
   * **Gateway Teltonika (`source/gateway/`):** el equipo previsto para los camiones es el FMC125, que habla TCP binario (Codec 8/8E), no HTTP; la placa propia ESP32 queda para más adelante. `codec.py` es el decodificador puro (y el encoder que usa el simulador); `server.py` autentica por IMEI (`devices.identifier`, sólo equipos `protocol='teltonika'` y activos), ingresa con `ingest_points` y responde el ACK; se corre con `python -m source.gateway` (`GATEWAY_*` en `.env.example`). Los registros sin fix GPS se rechazan como `no_gps_fix`, y un saludo de un equipo revocado o de otro protocolo queda como alerta `tcp_rejected`. Todo rechazado se confirma con ACK: asignar el camión al equipo **antes** de encenderlo, porque lo que llega sin asignación no se reenvía. En `docker-compose.yml` vive detrás del profile `gateway` porque publica un puerto: abrirlo en el firewall es acción del humano. `scripts/simulate_trucks.py --transport teltonika` emite por ese camino. Diseño en `odd/tasks/teltonika-gateway.md`.
   * **Alertas de ingesta (`source/models/alert.py`, `source/services/alerts.py`):** cada punto rechazado se agrupa en la alerta abierta de `(dispositivo, organización, tipo de problema)` y queda como `alert_occurrence` con su evidencia. Una alerta cerrada que vuelve a fallar abre una nueva enlazada por `previous_alert_id`. `GET /alerts` lista las abiertas de la organización (todas para `platform_admin`); `POST /alerts/{id}/close` exige `org_admin` y responde `404` sobre una alerta ajena. La organización se copia del dispositivo, así que una alerta de `no_assignment` también queda scoped. `plate` es la patente del camión donde el equipo está instalado **hoy** (asignación abierta), en la misma consulta y sólo si ese camión es de la organización de la alerta; si no, `null`, también para `platform_admin`: tras una transferencia, la empresa anterior no ve la patente de la nueva. Un camión que deja de reportar no genera alertas: es el estado «sin señal» de `/trucks/live`.

9. **Arranque, demo y despliegue:**
   * `scripts/bootstrap_platform.py` crea la organización interna y la cuenta `platform_admin`. Se corre **una vez por despliegue** y converge si se repite. Sin esto, una base vacía no tiene forma de emitir una invitación.
   * `scripts/seed_demo.py` crea o resetea (`--reset`) el tenant `Demo Corp`: `org_admin`, `member`, camiones y dispositivos `SIM-<id>`. Cada camión tiene **patente propia** (`TRUCK_PLATES`, por defecto `ABC123`, `DEF456`, `XYZ789`) para poder buscarlo; la lista la comparten el seed y el simulador, y el seed renombra si cambia. También siembra tres dadores de carga, un depósito (`Depósito Centro`, Plaza San Martín) y **un viaje por camión** (`DEMO-001/002/003`) con paradas tomadas del mismo circuito del simulador y ya resueltas: sin ellos la sección Rutas queda vacía y sin forma de crear el primero desde la UI. Las paradas de cada viaje salen del tercio del circuito que le toca a ese camión (los camiones comparten ruta con fases distintas), así que el mapa muestra destinos propios al seleccionar cada uno. El último viaje se siembra `done` para que quede un camión disponible y el formulario tenga a quién asignarle un viaje nuevo. El seed reescribe las paradas si cambiaron. El simulador, al quedarse sin viaje abierto, reabre el último terminado de cada camión (también el sembrado `done`). `--renew` (cron cada 15 min en la demo) hace lo mismo sin depender del worker: reinicia el mismo viaje de cada camión que terminó, sin crear filas: el progreso automático los cierra en ~11 minutos y clonar dejaría cientos de viajes por día. Nunca toca otras organizaciones ni la cuenta de plataforma, y falla si un camión o dispositivo ya pertenece a otra organización.
   * `seed_demo --history-days N` (0 por defecto, máximo 31; `scripts/demo_history.py`) escribe recorridos de los N días anteriores a hoy para los camiones de la demo, directo en la base y no por la ingesta (movería los viajes, y la asignación del equipo no cubre esas fechas): `tracking_points`, `ingested_points` y algún `rejected_ingest_points`. Es determinístico e idempotente (un día que ya tiene posiciones no se toca), saltea camiones ajenos o con un equipo no simulado y genera unos 400 puntos por camión y día (7 días y 3 camiones ≈ 6.800; 31 días ≈ 34.000), por debajo del `MAX_POINTS` (300 000 por camión) de los reportes. El simulador borra ese historial al arrancar salvo con `--keep-history`.
   * `Dockerfile` multi-stage: Node compila `frontend/dist`, Python corre la app. El entrypoint (`scripts/docker_entrypoint.sh`) migra, bootstrapea y siembra según `RUN_MIGRATIONS`, `BOOTSTRAP_PLATFORM` y `SEED_DEMO_ON_BOOT`, y después ejecuta el comando recibido.
   * El `Dockerfile` genera **dos imágenes**: `product` (por defecto, publicada como `itertrack`) y `demo` (`itertrack-demo`), que es la única con el simulador, el seed y sus datos. Un script nuevo de `scripts/` no entra en ninguna hasta agregarlo a su `COPY`. La app (`source/`) no puede importar nada de la demo.
   * `docker-compose.yml`: `caddy` (TLS), `web` (migra), `worker` (simulador, profile `demo`, `RUN_MIGRATIONS=false`), `gateway` (TCP Teltonika, profile `gateway`) y `postgres` (volumen nombrado, **sin puertos publicados**). La imagen se publica en GHCR desde `.github/workflows/publish-image.yml` al pushear a `main`, `develop` o un tag `v*`; ningún workflow actualiza la VM.
   * El runbook operativo está en `docs/DEPLOYMENT.md`.

10. **Destinos y viajes tercerizados (`source/services/destinations.py`, `source/models/destination.py`):**
   * `chargers` es el dador de carga (la empresa que terceriza el envío). Es una dimensión de la organización, **no** un inquilino: no tiene login ni invitaciones.
   * `trips` une dador, fecha, camión y chofer. **El chofer va en el viaje, no en el camión**: en tercerización el mismo camión rota de chofer por envío.
   * `external_ref` es idempotente por organización: un envío reenviado dos veces responde `409` en lugar de duplicarse.
   * **La coordenada es la fuente de verdad; la dirección es texto para mostrar.** Se resuelve una sola vez al importar y se guarda en `address_cache` por dirección normalizada (sin acentos, minúsculas). Reimportar la misma dirección no consulta al proveedor.
   * Lo que el geocoder no encuentra queda `needs_review=true` en `GET /destinations/pending`. No se inventa un centroide: un pin equivocado manda al chofer al lugar incorrecto.
   * El pin manual (`PATCH /trips/{id}/stops/{stop_id}`, sólo `org_admin`) resuelve el destino y **escribe la caché** con `resolved_by_user_id`. Una parada sin coordenada se puede ubicar siempre, también en un viaje cerrado (los cancelados siguen en la cola de revisión). Mover el pin de una ya ubicada exige viaje abierto y parada `pending`, si no `409`. Bloquea la fila del viaje y relee la parada después.
   * El proveedor vive detrás de la interfaz `Geocoder` (`source/services/geocoding.py`), inyectada con `Depends(get_geocoder)`. `GEOCODER_PROVIDER` acepta `none` (default, no llama a nadie), `nominatim` y `photon` (OpenStreetMap, pensado para autocompletar). `GET /destinations/suggest?q=` ofrece lugares reales mientras se escribe el destino (lista vacía sin proveedor; caché en memoria de 10 min); el formulario de Rutas los muestra y, al elegir uno, el viaje viaja con su coordenada (`geo_source=provided`). `DELETE /trips/{id}` (solo `org_admin`, `404` sobre uno ajeno) borra el viaje con sus destinos. Los tests siempre la sobrescriben y nunca salen a la red.
   * `trips.departure_at` es `datetime` con zona (no una fecha): "salir a las 07:30" no entra en un `date` y sin zona la salida se corre tres horas. El alta la guarda convertida a UTC y sólo acepta años entre 2000 y 2100.
   * `GET /trips` filtra por `charger_id`, `truck_id` y, según `departure_at`, por `from` y `to` (ISO 8601, sin zona es UTC, ambos extremos incluidos). Son opcionales por separado: el lado que falta queda abierto y no hay rango máximo. `from` posterior a `to`, o una fecha que no se puede llevar a UTC, responde `422`. Cada parada de las respuestas incluye `arrived_at` y `departed_at` (o `null`), que carga el progreso automático.
   * `depots` guarda nombre, lat/lng y `radius_m`. La **elegibilidad** de un camión no usa el radio: está disponible si está activo y no tiene viaje en `planned`/`in_progress` (`GET /trips/available-trucks`). El radio del depósito sí se usa para detectar la llegada (ver progreso automático).
   * `PATCH /depots/{depot_id}` (solo `org_admin`, `404` sobre uno ajeno) cambia `name`, `lat`/`lng` (siempre juntas) y `radius_m` con las mismas validaciones que el alta; campos extra o `null` responden `422` y un nombre repetido `400`. No hay borrado. En `/ajustes` la tarjeta «Depósito» (`DepotSection`) ofrece crearlo sólo si no hay ninguno —con uno solo los viajes lo asignan automáticamente— y si no, editarlo. La ubicación se completa con una sugerencia de `/destinations/suggest` o pegando `lat, lng`.
   * Lecturas con `get_current_user` y scoping por organización; escrituras con `require_org_admin`. Así `member` puede ver viajes pero no crearlos, y la sección Rutas le oculta el formulario.
   * La instancia pública de Nominatim no sirve en producción: 1 request/segundo y 4 por minuto para scripts periódicos. El análisis y las alternativas están en `odd/tasks/destinations.md`.
   * **Ruta por calles (`source/services/routing.py`):** `GET /trips/{id}/route` devuelve la geometría, la distancia y la duración del tramo hasta **la próxima parada** del viaje: arranca en la última posición medida del camión (o en el depósito si no reportó) y apunta a la primera parada `pending` con coordenada, en orden de `seq`. Una parada ya alcanzada (`arrived`) no se vuelve a pedir: el camión está en su radio y lo que sigue es la siguiente. El viaje es secuencial: no se dibuja el atajo a una parada posterior ni se puede entregar una parada antes que la anterior (`trip_progress._next_pending_stop`). La respuesta incluye `stop_id` y `stop_seq` para que el mapa sepa a qué parada apunta. El proveedor vive detrás de `Router` y se inyecta con `Depends(get_router)`; `ROUTING_PROVIDER` acepta `none` (default, el mapa dibuja una recta punteada) y `osrm` (`ROUTING_URL`, instancia propia en producción: la pública es solo para la demo). Sin origen o sin paradas ubicadas responde `409`; proveedor sin configurar `503`; proveedor caído o sin ruta `502`. El mapa recibe `[lat, lng]` ya ordenados y nunca reinterpreta el formato de OSRM. La ruta se pide al cambiar la selección, cuando cambia el estado de alguna parada y cuando el camión se aleja más de 120 m de la geometría guardada; en cada latido el trazo se recorta en la posición actual del camión.
   * **Editar un viaje abierto** (`planned`/`in_progress`; sólo `org_admin`, `404` sobre uno ajeno, `409` «El viaje ya no está abierto» sobre uno cerrado): `POST /trips/{id}/stops` (mismo cuerpo que una parada del alta) la agrega al final como `pending`, ubicada igual que en el alta, y responde `201` con el viaje completo; el viaje admite hasta `MAX_TRIP_STOPS` (200) paradas, después `409`. `PUT /trips/{id}/stops/order` (`{"stop_ids": [...]}`, sin repetidos) recibe **todas** las paradas `pending` en el orden nuevo: las demás conservan su `seq` y las pendientes se reparten los que ya ocupaban. Si el conjunto no coincide con las pendientes actuales responde `409` «Las paradas pendientes cambiaron; actualizá e intentá de nuevo». `DELETE /trips/{id}/stops/{stop_id}` quita una parada `pending` y responde `200` con el viaje: renumera las siguientes para no dejar huecos en `seq` y, si en un viaje `in_progress` sólo quedan `delivered`, lo pasa a `done`; una parada de otro viaje responde `404`, y una no pendiente o la única del viaje, `409` (para eso está borrar el viaje). Los tres bloquean la fila del viaje (`FOR UPDATE`), la misma que bloquea el progreso automático, y releen estado y paradas después del bloqueo. `POST /trips` con `replace_open_trip: true` sigue cancelando el viaje abierto para reemplazarlo.
   * **Reset del viaje:** `POST /trips/{id}/reset` (solo `org_admin`) deja el viaje `planned` y todas sus paradas `pending`, sin fechas de llegada ni salida. Lo usa el simulador al arrancar, para que una corrida nueva no herede las entregas de la anterior.
   * **Progreso automático (`source/services/trip_progress.py`):** cada punto aceptado por la ingesta mueve el viaje abierto del camión, **siempre en orden**: sólo se evalúa una parada, la que ya está `arrived` o, si no hay, la primera `pending` con coordenada (`_next_pending_stop`), así pasar cerca de la 3 antes de llegar a la 1 no marca nada. Entrar al radio del depósito (`depots.radius_m`) lo pasa a `in_progress`; entrar a 120 m de esa parada la marca `arrived` (y pasa el viaje a `in_progress` si seguía `planned`) y salir la marca `delivered`; cuando todas están `delivered` el viaje queda `done`. Una parada sin coordenada se saltea y mantiene el viaje abierto. La transacción es del llamador: el módulo no hace commit; el viaje abierto se lee con `FOR UPDATE` y el bloqueo dura hasta ese commit.

11. **Reportes (`source/services/reports.py`, `source/schemas/report.py`, `frontend/src/state/useReports.tsx`, `pages/ReportsPage.tsx`, `mobile/MobileReportsPage.tsx`):**
   * Lecturas sobre lo que la ingesta ya guarda; **no hay tablas ni migraciones**. `GET /reports/positions`, `/drives`, `/stops`, `/speeding`, `/summary` y `/logs`, con `truck_id`, `from`, `to` (ISO 8601; por defecto las últimas 24 h, máximo 31 días, `422` si el rango es inválido o una fecha extrema se sale del calendario) y `format=csv` para descargar.
   * Cada organización ve sus camiones; `platform_admin`, los de todas (a diferencia de `/trucks`, que le muestra sólo los de la suya), y un camión ajeno responde `404`. Los `/logs` se acotan por `devices.organization_id`. Todos los roles autenticados leen.
   * **Recorridos y detenciones se calculan al pedirlos**, a partir de la velocidad informada: un punto con `speed >= idle_below_kmh` de la organización del camión está en movimiento. Un corte de señal mayor a `stale_after_min` de esa organización parte el tramo (los valores por defecto `IDLE_BELOW_KMH` y `STALE_AFTER` están en `tracking.py`); una detención de menos de `MIN_STOP` (2 min, un semáforo) no parte el recorrido; un tramo de menos de `MIN_DRIVE_M` (100 m) es ruido de GPS y se descarta. En la interfaz se llaman **Recorridos** y **Detenciones** y no «viajes» y «paradas», porque esas palabras ya son los envíos y los destinos de la sección Rutas.
   * **Excesos de velocidad (`/speeding`, y su cantidad en `speeding` del JSON de `/summary`):** una racha de puntos consecutivos con `speed` mayor (no igual) al `speed_limit_kmh` de la organización del camión, con al menos `MIN_SPEEDING_POINTS` (3) puntos y `MIN_SPEEDING` (20 s) entre el primero y el último: un salto aislado del GPS no cuenta. La cortan un punto que no excede o más de `MAX_SPEEDING_GAP` (60 s) sin puntos, así que un equipo que reporta cada más de 60 s nunca registra excesos. Se usa el límite **actual** también para fechas pasadas (no se guarda su historia), y un exceso que cruza el borde del período queda recortado. `max_speed_kmh` sigue siendo el máximo de cualquier punto. No tiene pantalla todavía y no es la alerta del mapa, que mira sólo el último punto.
   * **En curso (`ongoing`, sólo en el JSON de `/stops` y `/speeding`):** el tramo llega al último punto del camión en el período, ese punto no es más viejo que `stale_after_min` (detenciones) o `MAX_SPEEDING_GAP` (excesos), y el período termina a lo sumo `ONGOING_MARGIN` (60 s) antes de ahora: de un período ya cerrado no se sabe cómo siguió. `end_at` y `duration_s` no cambian: llegan hasta el último reporte.
   * Topes: `MAX_ROWS` (5000) filas en el JSON de `/positions` y `/logs`, con `truncated` en la respuesta (`/drives`, `/stops`, `/speeding` y `/summary` devuelven la lista completa; el CSV tiene su tope, abajo), y para calcular tramos `MAX_POINTS` (300 000) puntos por camión y `MAX_POINTS_TOTAL` (1 000 000) entre todos los consultados: pasado alguno responde `422` pidiendo acotar (el primero nombra la patente; el segundo sugiere elegir un camión), porque truncar deformaría los recorridos. Se cuenta en la base antes de cargar, y los puntos se cargan y descartan de a un camión, sin objetos ORM: la VM tiene 1 GB.
   * **Tiempo sin datos (`no_data_s`, sólo en el JSON de `/summary`):** suma entera de los huecos mayores a `stale_after_min` entre el inicio del período, los puntos y el fin (o ahora, si es antes); sin ningún punto es todo el período. No es detención ni modifica `moving_s` y `stopped_s`. El MCP lo entrega como `minutos_sin_datos`.
   * **CSV (sólo el CSV; el JSON y las pantallas no cambian):** pensado para Excel es-AR. Separador `;`, coma decimal y BOM para los acentos. Las fechas van en hora local `dd/mm/yyyy HH:MM:SS` (`REPORT_TIMEZONE`, por defecto `America/Argentina/Cordoba`; sin tzdata en el entorno cae a UTC-3) y el encabezado dice la zona («Inicio (hora de Córdoba)»). Redondeo: velocidad 1 decimal, rumbo 0, coordenadas 6, distancia 2; la distancia sale en km y las duraciones en `h:mm:ss`, con la unidad en el encabezado. Resultado y Motivo van en español con las palabras de la pantalla (`lib/reportes.ts`). La protección contra inyección de fórmulas (texto que empieza con `=`, `+`, `-` o `@` se prefija con `'`) se aplica sólo a celdas de texto: un número negativo como `-31,400000` no lleva comilla. **Tope propio:** `CSV_MAX_ROWS` (50 000 filas; la pantalla conserva `MAX_ROWS`); si se supera, la última fila es una nota «Se muestran las primeras N filas; acotá el período o el camión» y la respuesta lleva `X-Truncated: true`. El frontend lo baja con `fetch` y no con un enlace, porque el pedido necesita el `Authorization`.
   * **Registros** une `ingested_points` (aceptados) y `rejected_ingest_points` (con su motivo y el payload recortado a `MAX_DATA_CHARS`). Es el equivalente al log de datos crudos de un servidor GPS: sirve para ver por qué un equipo no aparece en el mapa. El mensaje crudo (`data`, columna «Datos» del CSV) es sólo para `platform_admin`: para `org_admin` y `member` no viaja en la respuesta ni en el archivo; hora, equipo, patente, resultado y motivo los ven todos. En móvil se despliega con «Ver datos». No tiene columna de protocolo, aunque llegan por igual los puntos HTTP y los del gateway Teltonika (incluidos sus rechazos `no_gps_fix` y `tcp_rejected`).
   * Sin polling: es historia, se consulta al cambiar un filtro o al pedir «Actualizar».

12. **MCP remoto de sólo lectura (`source/mcp/`, `source/services/oauth.py`, `source/models/oauth.py`):**
   * Una aplicación de IA consulta la flota de una persona con su permiso (OAuth 2.1, clientes públicos con PKCE S256). Apagado salvo que `MCP_PUBLIC_URL` tenga el origen público: vacío, `/mcp`, `/oauth/*` y sus `.well-known` responden `404` y el SDK no se importa (ocupa unos 27 MB). Por eso **nada que se cargue siempre puede importar `source.mcp.montaje`, `proveedor`, `api` ni `server`**: sólo el `lifespan` de `main.py`, que crea un servidor nuevo por arranque.
   * `proveedor.py` implementa el servidor de autorización del SDK; `montaje.py` arma las rutas (`/oauth/register`, `/oauth/authorize`, `/oauth/token`, `/oauth/revoke`) y los límites; `server.py` tiene las ocho herramientas. `source/services/oauth.py` es la API de la SPA: `GET`/`POST /oauth/consent` (pantalla `/autorizar`), `GET /oauth/applications` y `DELETE /oauth/applications/{id}` (Ajustes). Sus errores llevan `detail` de texto.
   * **Las herramientas nunca tocan la base:** piden por `GET` a la propia API, en memoria, con un JWT interno de 60 s que lleva `solo_lectura`; `get_current_user` lo rechaza con `403` en cualquier otro método. Así heredan el alcance por organización. Un dato nuevo se agrega eligiendo campos uno por uno: notas, referencias externas y contacto del dador no salen, y chofer y destinatario sólo con `MCP_INCLUDE_NAMES=true`.
   * **Fechas en las herramientas:** hora de Córdoba. En las de reportes, sin fechas son las últimas 24 h; en `listar_viajes` filtran por la salida y el lado que falta queda abierto (`periodo_abierto` en `formato.py`), y el sobre trae `periodo` sólo si se pidió alguna. `detalle_viaje` da `llegada`, `salida` y `minutos_en_parada` de cada parada: las detecta el GPS a unos 120 m y no son un comprobante de entrega.
   * **Lo que agregan sobre la API:** `resumen_flota` trae `totales` de todos los camiones consultados, aunque `limite` recorte `items`, sumados antes de redondear. `detenciones` y `excesos_velocidad` traen `en_curso` (`ongoing`), y `alertas_equipos`, `patente` (`plate`: el camión donde está el equipo hoy).
   * Códigos y tokens son opacos y se guardan como hash SHA-256: un token MCP no sirve en la API ni el JWT de sesión en `/mcp`. Cada pedido verifica que el permiso no esté revocado, que el usuario siga habilitado, que no sea `platform_admin` y que su `token_version` sea la de cuando aceptó.
   * Uso en `docs/MCP.md`; decisiones y riesgos en `odd/tasks/mcp-oauth.md`.

13. **Geocercas (`source/services/geofence_detection.py`, `source/services/geofences.py`, `source/models/geofence.py`):**
   * Zonas circulares por organización (150 a 5000 m), para toda la flota o para los camiones elegidos. `ingest_points` llama a `track_geofences` con cada punto nuevo aceptado, en un savepoint propio: un error ahí se registra en el log y **nunca** pierde el punto GPS.
   * El primer punto sólo fija el lado. Un cambio se confirma con dos puntos seguidos y para salir hay que superar el radio más `EXIT_MARGIN_M` (50 m). Un punto con `recorded_at` igual o anterior al último evaluado no mueve el estado.
   * `geofence_states` se lee con `FOR UPDATE`: sin eso, dos lotes simultáneos duplican el evento. Al editar o borrar una zona, los estados se borran **antes** de tocar `geofences`, para no cruzarse con la ingesta.
   * `geofence_events` guarda todas las entradas y salidas y copia la zona como era; `is_alert` marca las que caen en el horario (hora local, `REPORT_TIMEZONE`, puede cruzar la medianoche). No son las alertas de ingesta de `/alerts` ni usan `depots`.
   * **Pantalla (`/geocercas`):** `state/useGeofences.ts` tiene los datos y el borrador; `components/Geofences.tsx`, las piezas que comparten `pages/GeofencesPage.tsx` y `mobile/MobileGeofencesPage.tsx`; `components/GeofenceMap.tsx` dibuja sobre el mapa que ya montó el layout y retira sus capas al salir. En móvil se edita en `/geocercas?zona=<id|nueva>`, y sólo ahí se ve el mapa. Los topes del radio están también en `lib/geocercas.ts`: si cambian en el modelo, cambiarlos ahí.
   * Todavía no hay notificación: la interfaz dice «Marcar como alerta», no «Avisar». Detalle en `odd/tasks/geocercas.md`.

---

## 5. Reglas Críticas de Seguridad y Secretos

1. **Nunca exponer secretos:**
   * **JAMÁS** escribas contraseñas reales, tokens o claves de base de datos en archivos rastreados por Git (`source/`, `alembic.ini.example`, etc.).
   * `.env` y `alembic.ini` están en `.gitignore`. Verifica siempre que tus cambios no intenten forzar su inclusión en Git.
   * Si agregas una nueva variable de configuración, regístrala con valores genéricos en [`.env.example`](./.env.example) y en `source/database/config.py`.
2. **Validación de entradas:**
   * Nunca confíes en los datos recibidos de clientes o módulos GPS externos. Valida tipos, formatos, longitudes y rangos numéricos.
3. **Prevención de Inyección:**
   * Utiliza siempre el ORM de SQLAlchemy o consultas parametrizadas. Nunca concatenes strings en consultas SQL.
4. **Nunca desplegar en la VM:** ningún agente ejecuta despliegues ni cambios en la VM de la demo. El deploy es decisión y acción del humano; el agente puede preparar push, documentar el runbook y leer diagnósticos si el humano lo pide explícitamente, pero `docker compose`/`ssh` contra la VM nunca de él.
5. **Datos de infraestructura fuera del repo (el repositorio es público):** ningún archivo versionado —código, docs, `odd/tasks/`, tests ni mensajes de commit— lleva IPs, hostnames que contengan una IP, usuarios SSH, rutas de claves, nombres de recursos cloud, rutas absolutas de una máquina personal (`/home/<usuario>/…`) ni hosts o dominios de instancias de clientes. Se usan placeholders (`<IP_VM>`, `<usuario>`, `<clave_ssh>`) y rutas relativas al repo. Los valores reales viven en un runbook privado del responsable del deploy, fuera del repo. Un agente que encuentre uno de estos datos no lo copia a ningún archivo versionado ni a su memoria del proyecto: lo reemplaza por un placeholder y avisa. El dominio público de la demo es la excepción, porque se comparte a propósito.

---

## 6. Guía para Cambios en Base de Datos (Alembic)

Cuando modifiques o crees modelos en `source/models/`:
1. Asegúrate de que el nuevo modelo esté importado en `source/models/__init__.py` (que `alembic/env.py` carga) para que `target_metadata = Base.metadata` lo detecte.
2. Genera la migración con Alembic:
   ```bash
   env/bin/alembic revision --autogenerate -m "descripcion_del_cambio"
   ```
3. Revisa el archivo generado en `alembic/versions/` para validar las instrucciones `upgrade()` y `downgrade()`.
4. Aplica la migración:
   ```bash
   env/bin/alembic upgrade head
   ```

---

## 7. Notas que no se ven en el código

* **`bcrypt` fijado en `4.0.1`** en `requirements.txt` por incompatibilidad de passlib 1.7.4 con bcrypt 5.x.
* **CI (`.github/workflows/ci.yml`):** corre en `push` y `pull_request` sobre `main` y `develop`, y a mano (`workflow_dispatch`). Los targets del `Makefile` invocan `env/bin/python`, por eso el workflow crea el venv antes de ejecutarlos. No necesita PostgreSQL: `tests/conftest.py` usa SQLite en memoria. La rama `IterTrack-Hardware` queda fuera de los triggers a propósito: no tiene tests Python.
* **Lint:** la configuración de `ruff` y `mypy` vive en `pyproject.toml`. `E501` y `B008` (`Depends(...)` en defaults) se ignoran a propósito, y `alembic/versions/` está excluido por ser código generado. El frontend se valida con `tsc` (parte del build) y `oxlint`; el CI no corre `oxlint`.
* **Decisiones de diseño por feature:** están en `odd/tasks/<feature>.md` (por ejemplo `invitation-codes`, `device-lifecycle`, `destinations`, `react-frontend-migration`). El estado actual de cada área está descrito en la sección 4.

---

## 8. Comandos Útiles para Agentes

* **Lint y typecheck de Python (ruff + mypy):**
  ```bash
  make check        # ruff check + mypy sobre source, scripts y tests
  ```
  Equivalente directo:
  ```bash
  env/bin/python -m ruff check source scripts tests
  env/bin/mypy source scripts tests
  ```
* **Compilar el frontend (necesario para servir `/`, `/register` y `/map`):**
  ```bash
  make frontend        # npm ci && npm run build en frontend/
  ```
  Si `frontend/dist` no existe, FastAPI responde `503` en esas rutas y los tests
  de SPA se saltean.

* **Correr exactamente lo que corre el CI (local):**
  ```bash
  make frontend && make check && make test
  ```
  Si esto pasa en local, el workflow de GitHub Actions pasa en el runner.
* **Comprobar carga de configuración:**
  ```bash
  env/bin/python -c "from source.database.config import settings; print('Config OK')"
  ```
* **Iniciar servidor de desarrollo:**
  ```bash
  env/bin/uvicorn source.main:app --reload --port 8000
  ```
* **Ver la flota moviéndose (migra, siembra demo, levanta API y simula):**
  ```bash
  make demo            # un solo comando; Ctrl+C corta la simulación
  make demo-completa   # además: 7 días de historia, escenario mixto y --keep-history
  ```
  Reutiliza la API si ya responde en `:8000` y toma `ADMIN_API_USER`/`ADMIN_API_PASSWORD` del `.env` raíz.
* **Ejecutar simulación de camiones:**
  ```bash
  make simulation                             # contra una API ya levantada
  env/bin/python scripts/simulate_trucks.py   # emite por HTTP (/devices/ingest); --transport teltonika usa el gateway
  env/bin/python scripts/simulate_trucks.py --count 3 --keep-history --scenario mixto
  make simulation SIMULATION_ARGS="--scenario sin-senal --scenario-scale 1"
  ```
* **Bootstrap de plataforma y demo (idempotentes):**
  ```bash
  env/bin/python -m scripts.bootstrap_platform
  env/bin/python -m scripts.seed_demo
  env/bin/python -m scripts.seed_demo --reset
  env/bin/python -m scripts.seed_demo --history-days 7
  ```
  Se invocan como módulo (`-m`) porque `source` no está en `sys.path` al ejecutar el archivo suelto.
* **Levantar el stack completo (requiere Docker):**
  ```bash
  docker compose up -d
  docker compose logs -f web
  ```

---

## 9. Política de Testing (obligatoria)

* Todo endpoint nuevo o modificado debe incluir tests en `tests/` (pytest).
* Los tests usan SQLite en memoria con `dependency_overrides` de `get_db` y `get_current_user` (ver `tests/conftest.py`).
* Correr antes de terminar cualquier tarea: `make test` y `make check`.
* Cambios en `frontend/`: correr `npm --prefix frontend run lint` y `npm --prefix frontend run build` (typecheck + build).
* Los tests que verifican el servido de la SPA y las regresiones de CSS necesitan `frontend/dist` (generado con `make frontend`) y se saltean si no existe.
* Se agradece cubrir: caso feliz + validación inválida (422) + duplicados/no encontrado (400/404).

## 10. Checklist para Endpoints Nuevos

1. Validación con Pydantic en `source/schemas/` (rangos con `Field(ge=..., le=...)`).
2. `db: Session = Depends(get_db)` en la firma.
3. Lecturas con `Depends(get_current_user)`; escrituras con `Depends(require_org_admin)` o la dependencia de rol que corresponda (`member` es de sólo lectura).
4. `HTTPException` con códigos semánticos (400/401/403/404/422).
5. Tag del router correcto.
6. Test asociado en `tests/`.

## 11. Roadmap del Producto

Ver [ROADMAP.md](./ROADMAP.md) para la visión completa: dashboard web de flota, estadísticas logísticas y alertas de seguridad (desvíos, caída de combustible, geocercas). Todo desarrollo nuevo debe alinearse con esa hoja de ruta.
