# 🚚 IterTrack - GPS Tracking System

Plataforma de rastreo y telemetría satelital GPS para flotas de camiones en tiempo real. Backend en **FastAPI** con **PostgreSQL** (SQLAlchemy 2.0 + Alembic), panel web en **React 19 + TypeScript + Vite**, simulador de flota y gateway TCP para equipos **Teltonika FMC125**.

[![CI](https://github.com/octa-afk/IterTrack/actions/workflows/ci.yml/badge.svg)](https://github.com/octa-afk/IterTrack/actions/workflows/ci.yml)

---

## 📑 Tabla de Contenidos

1. [Características](#-características)
2. [Arquitectura](#-arquitectura)
3. [Estructura del Proyecto](#-estructura-del-proyecto)
4. [Instalación](#️-instalación)
5. [Ejecución y pruebas](#️-ejecución-y-pruebas)
6. [Simulación de telemetría](#-simulación-de-telemetría)
7. [Hardware (Teltonika FMC125)](#-hardware-teltonika-fmc125)
8. [API, roles y seguridad](#-api-roles-y-seguridad)
9. [Demo pública y despliegue](#-demo-pública-y-despliegue)
10. [Documentación relacionada](#-documentación-relacionada)

---

## 🚀 Características

* **Panel en vivo:** mapa **Leaflet + MapLibre** (mosaicos de OpenFreeMap) con el marcador de cada camión rotado según su rumbo. Al seleccionar uno se dibujan sus paradas y la ruta hasta la próxima, y su detalle (velocidad, combustible, chofer, rumbo y gráfico) aparece en una tarjeta debajo del listado de flota.
* **Secciones:** `Panel` (mapa), `Camiones` (tabla de flota), `Rutas` (viajes y destinos), `Reportes` (posiciones, recorridos, detenciones, resumen y registros, con descarga en CSV) y `Ajustes` (perfil, seguridad, equipo y parámetros de la flota). Hay vistas propias para móvil.
* **Viajes tercerizados:** dador de carga, camión, chofer y paradas con coordenada. El mapa dibuja la ruta por calles hasta la próxima parada y el viaje avanza solo con la telemetría.
* **Ingesta por dispositivo:** los equipos Teltonika entran por un gateway TCP y se identifican por IMEI; los HTTP emiten por `POST /devices/ingest` con un token propio (hash SHA-256, visible una sola vez). No hay forma de inyectar posiciones con una cuenta humana.
* **Alertas de ingesta:** los puntos rechazados se agrupan por equipo y tipo de problema, con su evidencia.
* **Multi-organización:** roles `platform_admin`, `org_admin` y `member`. Salvo para `platform_admin`, ningún listado cruza organizaciones, y un recurso ajeno responde `404`.
* **Autenticación:** OAuth2 + JWT con contraseñas hasheadas con bcrypt. El registro exige un código de invitación.
* **Consultas desde una IA (MCP):** una aplicación compatible puede leer la flota de una persona con su permiso, sin escribir nada. Apagado por defecto; ver [`docs/MCP.md`](./docs/MCP.md).
* **Continuar con Google:** quien ya tiene cuenta puede vincular Google en Ajustes y entrar sin contraseña. Apagado por defecto; ver [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) (sección 7d).

---

## 🏗 Arquitectura

```mermaid
flowchart LR
    HW["Teltonika FMC125"] -->|"TCP Codec 8/8E + IMEI"| GW["Gateway (source/gateway/)"]
    GW --> PG
    SIM["Simulador"] -->|"POST /devices/ingest + token"| API
    API["FastAPI (source/)"] --> PG[("PostgreSQL")]
    API -.->|"direcciones / rutas"| EXT["Geocoder y Router opcionales"]
    UI["SPA React (frontend/)"] -->|"polling + Bearer JWT"| API
```

**Protocolos:** por ahora no se usa MQTT ni hay un broker. La API, el panel web y el simulador trabajan por **HTTP(S)**; la única excepción es el FMC125, que no habla HTTP y entra por **TCP** al gateway.

El flujo completo, las decisiones y el detalle de cada capa están en [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md).

---

## 📂 Estructura del Proyecto

```text
IterTrack/
├── source/            # Backend FastAPI: models/, schemas/, services/, database/, gateway/ y mcp/
├── frontend/          # SPA React 19 + TypeScript + Vite (se compila a frontend/dist)
├── alembic/           # Migraciones
├── scripts/           # Simulador, bootstrap, seed de demo y circuitos de Córdoba
├── tests/             # Suite pytest (SQLite en memoria)
├── deploy/            # .env.example del despliegue (cuentas de la demo)
├── Dockerfile         # Multi-stage: Node compila la SPA, Python corre la app
├── docker-compose.yml # caddy, web, worker, gateway y postgres
├── Caddyfile          # TLS
├── docs/              # ARCHITECTURE, CRISTAL, DEPLOYMENT y MCP
├── odd/tasks/         # Decisiones de diseño por feature
├── AGENTS.md          # Reglas para agentes de IA
└── ROADMAP.md         # Visión de producto
```

---

## ⚙️ Instalación

**Requisitos:** Python 3.12+, PostgreSQL, Node.js 22+ y Git.

```bash
git clone git@github.com:octa-afk/IterTrack.git
cd IterTrack
python3 -m venv env
source env/bin/activate
pip install -r requirements.txt
cp .env.example .env              # completá DATABASE_URL y SECRET_KEY
cp alembic.ini.example alembic.ini
alembic upgrade head
make frontend                     # compila frontend/dist
```

> `SECRET_KEY` debe tener **al menos 32 caracteres** (la app no arranca con una más corta). Generá una con `python -c "import secrets; print(secrets.token_urlsafe(32))"` y no la subas a Git. `.env` y `alembic.ini` están en `.gitignore`.

Una base recién migrada no tiene usuarios y el registro exige un código de invitación. Para salir de ese círculo, creá la cuenta dueña de la plataforma y, opcionalmente, la demo (ambos comandos son idempotentes y leen credenciales del entorno, ver `.env.example`):

```bash
env/bin/python -m scripts.bootstrap_platform
env/bin/python -m scripts.seed_demo
```

---

## ▶️ Ejecución y pruebas

```bash
uvicorn source.main:app --reload --port 8000
```

* Login: <http://127.0.0.1:8000/> · Panel: <http://127.0.0.1:8000/map>
* Swagger UI: <http://127.0.0.1:8000/docs> · ReDoc: <http://127.0.0.1:8000/redoc> (requieren `ENABLE_DOCS=true` en el `.env`; vienen apagados)

Sin `frontend/dist`, las rutas de la SPA responden `503`.

**Frontend con recarga en caliente:** con la API en `:8000`, corré `npm run dev` dentro de `frontend/` (<http://localhost:5173>). Vite proxya la API a `:8000`.

**Pruebas (lo mismo que corre el CI):**

```bash
make frontend && make check && make test   # build + ruff/mypy + pytest
npm --prefix frontend run lint             # oxlint
```

Los tests no necesitan PostgreSQL. Los de SPA y CSS se saltean si falta `frontend/dist`.

---

## 🛰 Simulación de telemetría

El simulador emite por `POST /devices/ingest` o, con `--transport teltonika`, por TCP al gateway como un FMC125 (hay que tenerlo corriendo: `python -m source.gateway`). Con un viaje abierto, cada camión va por donde el mapa dibuja: la ruta hasta la próxima parada (o una recta, sin proveedor de ruteo), y la vuelve a pedir si el viaje cambia. Sin viaje, recorre su propio circuito urbano de Córdoba (georreferenciado con OSRM, datos de OpenStreetMap bajo ODbL).

```bash
make demo          # migra, siembra la demo, levanta la API y simula; Ctrl+C corta
make demo-completa # igual, con 7 días de historia para Reportes y escenarios en vivo
make demo-alertas  # igual, con excesos de velocidad y salidas de geocerca a cada rato
make simulation    # solo el simulador, contra una API ya levantada
make demo SIMULATION_COUNT=5 SIMULATION_INTERVAL=1
```

Las credenciales salen de `ADMIN_API_USER` y `ADMIN_API_PASSWORD` en el `.env` raíz (o `scripts/.env`). Sin ellas el simulador aborta con código 1.

* Aprovisiona un dispositivo `SIM-<id>` por camión y **saltea** los camiones ocupados por hardware real; `--force` lo revoca.
* Al arrancar borra el historial de sus propios camiones; `--keep-history` lo conserva.
* Si no hay viaje abierto, reabre el último terminado para que el mapa tenga ruta.
* Si la API o el ruteo fallan, espera en el lugar (de 5 a 60 s) en vez de inventar un recorrido.

**Para probar más cosas:** `--scenario` acepta `exceso`, `detencion`, `sin-senal`, `datos-invalidos`, `mixto` o `alertas` (por defecto `normal`), y se puede pasar con `make simulation SIMULATION_ARGS="--scenario exceso"`. El corte de señal tarda lo que diga «Ajustes → Estados de la flota» (10 min por defecto): bajalo a 2 para verlo antes. `alertas` crea una geocerca «Prueba de alertas · patente» por camión y la borra al cortar con Ctrl+C. `--scenario-scale` acorta o alarga las duraciones, pero por debajo de los umbrales reales no se ve el efecto.

**Historia para los reportes:** `python -m scripts.seed_demo --history-days 7` (hasta 31) genera recorridos de días anteriores para la flota de la demo. Para que el simulador no los borre al arrancar, usá `--keep-history`.

---

## 🔌 Hardware (Teltonika FMC125)

Por ahora el equipo del camión es un **Teltonika FMC125**: habla TCP (Codec 8/8E) con el gateway (`source/gateway/`, puerto 5027 por defecto) y se da de alta con su IMEI y `protocol: teltonika`. Hay que asignarle el camión **antes** de encenderlo. Puesta en marcha en [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) (sección 7b).

La placa propia con **ESP32** (LilyGO T-A7670SA, Arduino IDE) queda para más adelante. Los datasheets, la planificación y las primeras pruebas están en la rama `IterTrack-Hardware`.

---

## 📡 API, roles y seguridad

La referencia completa e interactiva de endpoints es **Swagger** en `/docs`, apagada por defecto (`ENABLE_DOCS=true` en desarrollo). Los grupos principales:

| Grupo | Endpoints | Quién |
|---|---|---|
| Auth | `/auth/register`, `/auth/login`, `/auth/me`, `/auth/me/password`, `/auth/me/sessions/revoke`, `/auth/google/*` | Público / Bearer |
| Camiones | `/trucks`, `/trucks/live`, `/trucks/{id}/location`, `/trucks/{id}/iter` | Bearer (alta: `org_admin`) |
| Dispositivos | `/devices` (alta, reasignar, rotar token, revocar) | admin (todo menos listar y dar de alta: sólo `org_admin`) |
| Ingesta | `POST /devices/ingest` | Token de dispositivo |
| Viajes | `/chargers`, `/depots`, `/depots/{id}`, `/trips`, `/trips/{id}/route`, `/destinations/pending` | Bearer (escritura: `org_admin`) |
| Alertas | `/alerts`, `/alerts/{id}/close` | Bearer (cerrar: `org_admin`) |
| Geocercas | `/geofences`, `/geofences/{id}`, `/geofences/events` | Bearer (escritura: `org_admin`) |
| Organizaciones | `/organizations`, `/organizations/{id}/invitation`, `/organizations/{id}/members`, `/organizations/{id}/members/{user_id}` | admin (crear: `platform_admin`; rotar o revocar la invitación e integrantes: `org_admin`) |
| Ajustes | `/organizations/{id}/settings` (velocidad máxima y estados de la flota) | Bearer (cambiar: `org_admin`) |
| Reportes | `/reports/positions`, `/reports/drives`, `/reports/stops`, `/reports/summary`, `/reports/logs` | Bearer |
| MCP | `/mcp`, `/oauth/*` (apagado por defecto) | Permiso OAuth de cada persona |

**Autenticación en la API:** `POST /auth/login` con `username` y `password` como *form-data* devuelve un JWT; se envía como `Authorization: Bearer <token>` (expira según `ACCESS_TOKEN_EXPIRE_MINUTES`, 60 por defecto). `POST /auth/register` exige un `invitation_code` activo; uno revocado o vencido responde `400`. Un usuario deshabilitado no puede iniciar sesión (`403`).

**Roles** (reforzados por un `CHECK CONSTRAINT` en la base):

| Rol | Alcance | Puede |
|---|---|---|
| `platform_admin` | Toda la plataforma | Crear organizaciones, dar de alta camiones y dispositivos en cualquiera, transferir camiones y leer reportes, dispositivos y alertas de todas |
| `org_admin` | Una organización | Camiones, dispositivos, viajes, invitaciones e integrantes de la suya |
| `member` | Una organización | Solo lectura: mapa, camiones, viajes y reportes |

**Seguridad:**
* Login y registro tienen límite de intentos (`429` tras 5 fallos por minuto por IP + usuario o 20 por IP, y 10 registros por hora por IP), en memoria y pensado para un solo proceso de uvicorn.
* Nunca se versionan secretos. Las contraseñas se guardan con bcrypt y `UserResponse` nunca expone el hash.
* Las coordenadas se validan en los esquemas Pydantic (`-90 ≤ lat ≤ 90`, `-180 ≤ long ≤ 180`).
* El CI (`.github/workflows/ci.yml`) corre en cada push y PR sobre `main` y `develop`.

---

## 🎬 Demo pública y despliegue

La demo corre en un host aislado con su propia base. El login tiene un botón **«Entrar a la demo»** que aparece solo si el servidor tiene `DEMO_MODE=true`; las credenciales las entrega `GET /config`, no el bundle.

| Cuenta | Rol | Para qué |
|---|---|---|
| `demo` | `member` | Solo lectura; es la cuenta con la que entra el botón |
| `demo-admin` | `org_admin` de `Demo Corp` | Seed y operación; **no es pública** |

La contraseña de `demo` es pública por diseño ([`deploy/.env.example`](./deploy/.env.example)). Las de `demo-admin` y `platform_admin` nunca salen del servidor: con el admin público, cualquiera podía borrar el historial o desactivar camiones. Los datos se resetean cada 24 h y un cron cada 15 min reinicia los viajes terminados.

El despliegue usa imágenes publicadas en **GHCR** con Docker Compose (Caddy para TLS, `web` y Postgres sin puertos publicados). Hay dos: `itertrack` es el producto, sin nada de demo, e `itertrack-demo` agrega el simulador y el seed; el servicio `worker` solo arranca con el profile `demo` y `gateway` (Teltonika) con el profile `gateway`. El runbook completo está en [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md).

---

## 📚 Documentación relacionada

* [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md): arquitectura y flujo de datos.
* [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md): despliegue y operación.
* [`docs/MCP.md`](./docs/MCP.md): conectar una aplicación de IA.
* [`odd/tasks/`](./odd/tasks): decisiones de diseño por feature (por ejemplo `destinations.md` e `ingest-alerts.md`).
* [`ROADMAP.md`](./ROADMAP.md): visión de producto.
* [`AGENTS.md`](./AGENTS.md): reglas para agentes de IA.
