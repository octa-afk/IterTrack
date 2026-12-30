# Despliegue — IterTrack

Runbook operativo de la demo pública. Decisiones tomadas el 2026-10-23; el historial completo está en [`odd/tasks/demo-deployment.md`](../odd/tasks/demo-deployment.md).

## 1. Qué se despliega

Una demo **aislada**: su propio host, su propia base, y credenciales públicas que no dan acceso a ningún dato de un cliente real.

```mermaid
flowchart LR
    B["Navegador del visitante"] -->|HTTPS| C["Caddy<br/>TLS automático"]
    C --> W["web<br/>FastAPI + SPA"]
    W --> P[("Postgres<br/>volumen pgdata")]
    K["worker<br/>simulador por dispositivo"] -->|POST /devices/ingest| W
```

La demo son cuatro servicios en un solo host (`docker-compose.yml`), más el `gateway` opcional para equipos Teltonika (sección 7b):

| Servicio | Qué hace | Regla |
|---|---|---|
| `caddy` | TLS y reverse proxy | Único que publica puertos (80/443), salvo el `gateway` si se activa |
| `web` | FastAPI + SPA | Único que corre migraciones |
| `worker` | Flota simulada de la demo | Profile `demo`; `RUN_MIGRATIONS=false` |
| `postgres` | Base de datos | **Sin puertos publicados** |

### Producto y demo

Son dos despliegues separados (host, base, `.env`, dominio y claves propios) del mismo código. Cambian la imagen y la configuración:

| | Demo | Producto |
|---|---|---|
| Imagen (`IMAGE`) | `ghcr.io/octa-afk/itertrack-demo:main` | `ghcr.io/octa-afk/itertrack:main` |
| `COMPOSE_PROFILES` | `demo` | sin definir |
| `SEED_DEMO_ON_BOOT` | `true` | sin definir (`false`) |
| `DEMO_MODE` | `true` | sin definir (`false`) |
| Servicios | `caddy`, `web`, `worker`, `postgres` | `caddy`, `web`, `postgres` |
| Cron de reset y renovación | sí | no |

La imagen del producto no trae el simulador, el seed ni los circuitos: aunque alguien active el profile `demo` por error, no hay qué ejecutar. No copies el `.env` de la demo para armar el del producto.

> **Migrar una demo ya desplegada.** Hacerlo **antes** del primer `pull` posterior a este cambio: en el `.env` de la VM poné `IMAGE=ghcr.io/octa-afk/itertrack-demo:main`, `COMPOSE_PROFILES=demo` y `SEED_DEMO_ON_BOOT=true`, y copiá el `docker-compose.yml` nuevo. Con el compose viejo y la imagen del producto, `web` no arranca porque el entrypoint busca el seed.

## 2. Dónde se hostea

**Azure for Students**, una VM `Standard_B2ats_v2` en **`chilecentral`**, con Docker Compose.

> **Dos restricciones reales de la suscripción de estudiante, verificadas el 2026-10-23.** No son evidentes en el portal y cuestan una hora de diagnóstico:
>
> 1. **Política de regiones.** La suscripción trae asignada la política `sys.regionrestriction` (*Allowed resource deployment regions*) con una lista cerrada: `chilecentral`, `southafricanorth`, `newzealandnorth`, `canadacentral` y `northcentralus`. Desplegar en `brazilsouth` o `eastus2` falla con `RequestDisallowedByAzure`, un error que la CLI de Azure reporta como un `RuntimeError` sin cuerpo.
> 2. **`B1s` no está disponible para esta oferta.** El catálogo lo marca `NotAvailableForSubscription` en las diez regiones consultadas, incluidas las permitidas por la política. `Standard_B2ats_v2` (2 vCPU, 1 GB, x64) **sí** está disponible en `chilecentral` y también entra en las 750 h gratuitas.
>
> Consulta rápida antes de elegir región y tamaño:
>
> ```bash
> az policy assignment list --query "[].{name:name, params:parameters}" -o json
> az vm list-skus -l chilecentral --size Standard_B2ats_v2 --resource-type virtualMachines -o table
> ```

Motivos:

- **750 h/mes gratis durante 12 meses** de VM `B1s` / `B2pts v2` / `B2ats v2`, más USD 100 de crédito, **sin tarjeta de crédito**, renovable mientras siga siendo estudiante. De los tres, en la práctica solo `B2ats_v2` está disponible en las regiones permitidas.
- **Chile Central está más cerca de Córdoba que Brazil South**, así que la restricción de política no empeora la latencia: la mejora.
- **AWS queda descartado**: su free tier 2026 da hasta USD 200, pero la cuenta **se cierra sola a los 6 meses**, así que no sirve para una demo permanente.
- La alternativa sin administrar servidor es **Heroku** (USD 13/mes durante 24 meses con el Student Pack), pero no permite un worker separado para el simulador.

## 3. Reglas de portabilidad

El objetivo es poder mudarse de host en una hora. Para eso:

| Decisión | Por qué |
|---|---|
| Imagen en **GHCR**, no en un registry del proveedor | Cualquier host puede hacer `docker pull` |
| Dominio en **Namecheap**, no en Azure DNS | Mudarse = cambiar el registro A |
| **Postgres en Docker** con volumen nombrado | No hay que migrar desde un servicio administrado |
| Nada de Azure Blob, Entra ID ni ingress propio | La app no conoce al proveedor |
| Todo por variables de entorno | No hay configuración compilada por host |

Lo único atado a Azure es la VM que alquila. Cuando vencen los 12 meses, se levanta el mismo `compose` en otro lado.

## 4. Prerrequisitos

1. Cuenta de **Azure for Students** activa (con email institucional).
2. Un **dominio** apuntando a la VM (registro `A`). El `.me` gratuito de Namecheap del Student Pack alcanza.
3. La imagen publicada en GHCR por el workflow `publish-image.yml`. Publica un tag por rama al pushear a `main` o `develop`: el despliegue sale de `main`, así que el tag es `:main` (`IMAGE=ghcr.io/octa-afk/itertrack-demo:main` en el `.env` de la VM de la demo, `itertrack:main` en la del producto; el compose cae a `:latest`, que sólo se publica al pushear un tag `v*`). **Verificar que el run esté en verde antes de desplegar**: `docker manifest inspect` devuelve `unauthorized` tanto si el paquete es privado como si el tag no existe.
4. Acceso SSH a la VM.
5. Un **Personal Access Token** de GitHub con scope `read:packages`, si el paquete de GHCR es privado.

> **El repositorio es público**, pero el paquete de GHCR tiene su propia visibilidad. Si el paquete es privado, la VM debe autenticarse antes de hacer `pull`. Dos caminos:
>
> - **Recomendado:** PAT con `read:packages` y `docker login ghcr.io` en la VM.
> - Alternativa: poner el paquete como público en *Package settings → Change visibility*. Evita el token.
>
> Son dos paquetes (`itertrack` e `itertrack-demo`), cada uno con su visibilidad.
>
> El token del PAT **no** va al repositorio ni al `docker-compose.yml`: se guarda en `~/.docker/config.json` de la VM.

## 5. Primer despliegue

La VM **no necesita clonar el repositorio**: le bastan tres archivos (`docker-compose.yml`, `Caddyfile` y `.env`) y permiso para hacer `pull` de la imagen. Eso mantiene el host desacoplado del código y evita guardar credenciales de Git ahí.

```bash
# En la VM
sudo apt update && sudo apt install -y docker.io docker-compose-v2
sudo usermod -aG docker "$USER"   # cerrar sesión y volver a entrar

mkdir -p ~/itertrack && cd ~/itertrack

# Autenticación contra GHCR (solo si el paquete es privado)
echo "<PAT con read:packages>" | docker login ghcr.io -u octa-afk --password-stdin
```

```bash
# Desde tu máquina, en el repo
scp docker-compose.yml Caddyfile deploy/.env.example <usuario>@<IP_VM>:~/itertrack/
```

```bash
# En la VM
cd ~/itertrack
mv .env.example .env
# completar DOMAIN, POSTGRES_PASSWORD, SECRET_KEY,
# PLATFORM_ADMIN_PASSWORD, DEMO_ADMIN_PASSWORD y ADMIN_API_PASSWORD (iguales),
# y la contraseña de Postgres dentro de DATABASE_URL

# La ruta por calles hasta la próxima parada: sin esto el mapa cae al
# respaldo (recta punteada). La instancia pública de OSRM es solo para la demo:
# ROUTING_PROVIDER=osrm
# ROUTING_URL=https://router.project-osrm.org

# La base tiene que ser accesible desde el host del compose:
# DATABASE_URL=postgresql+psycopg2://itertrack:<pass>@postgres:5432/itertrack_db

docker compose up -d
docker compose ps
docker compose logs -f web
```

En el primer arranque el entrypoint, en este orden: `alembic upgrade head` → bootstrap de plataforma → seed de demo. Todo es idempotente, así que reiniciar no duplica nada.

## 6. Verificación

```bash
curl -fsS https://TU_DOMINIO/health          # {"status":"ok"}
curl -fsS https://TU_DOMINIO/ | head -5      # index.html de la SPA

# Login de la demo
curl -fsS -X POST https://TU_DOMINIO/auth/login \
  -d "username=demo-admin" -d "password=<DEMO_ADMIN_PASSWORD>"
```

En el navegador: `/` muestra el login, `/map` el panel, y los camiones de `Demo Corp` se mueven cada 2 segundos.

Checklist mínimo:

- [ ] `GET /health` responde 200.
- [ ] La SPA carga y el botón **Entrar a la demo** aparece y entra al mapa.
- [ ] `GET /config` incluye `"demo":{"enabled":true,...}` con la cuenta de **solo lectura** (`DEMO_USERNAME`), nunca `demo-admin`.
- [ ] `GET /alerts` responde `401` sin token (el router está registrado) y `200 []` con la cuenta de la demo. Con un equipo mal aprovisionado aparece una alerta abierta.
- [ ] El registro con el código de la demo responde `400`: la invitación nace revocada.
- [ ] El mapa muestra 3 camiones moviéndose.
- [ ] En Rutas, un viaje pasa solo de **Planificado** a **En curso** y sus paradas se van marcando: el estado lo mueve el camión al pasar cerca (120 m), no el operador.
- [ ] `demo-admin` recibe 403 al intentar crear una organización.
- [ ] El owner de plataforma (no público) ve `IterTrack` y `Demo Corp`.

## 7. Operación

**Entrar a la VM**

```bash
ssh -i <clave_ssh> <usuario>@<IP_VM>
```

**Ver logs**

```bash
docker compose logs -f web
docker compose logs -f worker
tail -f ~/renew.log    # reposición de viajes de la demo (cada 15 min)
tail -f ~/reset.log    # reset diario del tenant de demo
```

**¿Está viva la demo?** El worker puede parecer sano (`Up`) y no estar ingiriendo nada: el estado real es si entran puntos.

```bash
# En la VM: los últimos puntos y su antigüedad por camión
docker compose exec -T web python - <<'PY'
from datetime import UTC, datetime, timedelta
from source.database.database import SessionLocal
from source.models.ingestion import IngestedPoint
from source.models.truck import TrackingPoint

db = SessionLocal()
now = datetime.now(UTC)
print("ingeridos últimos 10 min:",
      db.query(IngestedPoint).filter(IngestedPoint.received_at >= now - timedelta(minutes=10)).count())
for tid in (1, 2, 3):
    last = db.query(TrackingPoint).filter(TrackingPoint.truck_id == tid).order_by(TrackingPoint.id.desc()).first()
    print(tid, last and f"hace {(now - last.received_at).total_seconds():.0f} s")
db.close()
PY
```

**Reiniciar el worker borra el recorrido de sus camiones.** Desde que cada corrida
arranca limpia, el worker borra el historial de los camiones que simula antes del
primer punto (nunca el de un camión con hardware real). Es lo esperado: los
trazados del mapa empiezan de cero después de un `restart`.

Si el worker muestra `Ingesta rechazada (401): {"detail":"Invalid device credentials"}` y `No se pudieron listar dispositivos (401)` a la vez, perdió el token del dispositivo **y** la credencial para recuperarlo: reiniciar `docker compose restart worker` lo devuelve al ruedo. Las imágenes con el fix de re-autenticación se recuperan solas.

**Rebarrer la demo** (borra y recrea solo el tenant de demo; no toca la cuenta de plataforma)

```bash
docker compose exec web python -m scripts.seed_demo --reset
```

Para automatizarlo, un cron del host cada 24 h con el mismo comando. Es necesario para que la demo vuelva a un estado conocido: borra las cuentas y los datos que se hayan acumulado en el tenant.

La VM tiene dos cron instalados, los dos con `/usr/bin/docker` absoluto (cron no
hereda el PATH interactivo) y el log en el home, que sobrevive a un reinicio:

```cron
0 4 * * *  cd /home/<usuario>/itertrack && /usr/bin/docker compose exec -T web python -m scripts.seed_demo --reset >> /home/<usuario>/reset.log 2>&1
*/15 * * * * cd /home/<usuario>/itertrack && /usr/bin/docker compose exec -T web python -m scripts.seed_demo --renew >> /home/<usuario>/renew.log 2>&1
```

El `cd` no es opcional: `docker compose` busca el compose en el directorio actual
y cron arranca en `$HOME`.

**Mantener la demo con viajes en curso** (cron cada 15 min)

El progreso automático cierra cada viaje al entregar la última parada. El worker
reabre solo el último viaje terminado de cada camión; este cron cubre el caso en
que no lo haga (por ejemplo, si está detenido). El comando **reinicia el mismo viaje** (`DEMO-001/002/003`) de cada
camión que terminó —vuelve a `planned` con las paradas pendientes— y no toca nada
más del tenant. No crea filas nuevas: con un cron cada 15 minutos, clonar dejaría
cientos de viajes por día en la lista de Rutas:

```bash
docker compose exec -T web python -m scripts.seed_demo --renew
```

La línea de cron es la segunda del bloque de arriba.

Para comprobar que cron lo ejecuta de verdad —y no sólo que el comando funciona a
mano— se puede dejar un minuto en `* * * * *`, esperar a que aparezca la línea en
el log y volver a `*/15`.

> El reset borra los dispositivos del tenant. En imágenes viejas, el worker se queda con tokens inválidos y sin forma de renovarlos: después del reset hay que hacer `docker compose restart worker`. Con el fix de re-autenticación ya no hace falta.
>
> **El cron corre con la hora del host, que está en UTC**: `0 4 * * *` son las 01:00 de Argentina. Si la demo se va a mostrar de madrugada, conviene moverlo.

**Actualizar la imagen**

```bash
docker compose pull && docker compose up -d
```

Los workflows del repo sólo publican la imagen en GHCR; ninguno actualiza la VM. Si el gateway está en uso, `gateway` tiene que estar en `COMPOSE_PROFILES` para que estos comandos lo incluyan (sección 7b).

> La VM tiene su **propia copia** de `docker-compose.yml`, no la del repo. Si un cambio toca el comando del `worker` o las variables del compose, hay que volver a copiarlo antes de recrear:
>
> ```bash
> # desde tu máquina, en el repo
> scp docker-compose.yml <usuario>@<IP_VM>:~/itertrack/
> ```
>
> Ejemplo real: al retirar el modo usuario del simulador, el `worker` dejó de aceptar `--mode device` y un `pull` sin actualizar el compose lo deja en `unrecognized arguments`.

**Backup y restore** (los datos viven en el volumen `pgdata`)

```bash
docker compose exec -T postgres pg_dump -Fc -U itertrack itertrack_db > backup.dump
docker compose exec -T postgres pg_restore -d itertrack_db -U itertrack --clean < backup.dump
```

**Mirar la base desde tu máquina** (sin exponer el puerto)

Postgres no publica puertos en la VM, así que el túnel apunta a la IP interna del contenedor (cambia si se recrea):

```bash
# En la VM
docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(docker compose ps -q postgres)"

# Desde tu máquina
ssh -L 5433:<IP_CONTENEDOR>:5432 -i <clave_ssh> <usuario>@<IP_VM>
# DATABASE_URL=postgresql+psycopg2://itertrack:<pass>@localhost:5433/itertrack_db
```

> `<IP_VM>`, `<usuario>` y `<clave_ssh>` son placeholders. Los valores reales de la VM viven en el runbook privado del responsable del deploy, **fuera del repo** (ver `AGENTS.md`, sección 5).

> Nunca corras migraciones desde tu máquina contra la base de la VM. Migra solo el contenedor `web`.

### Límite del cuerpo de los pedidos

`Caddyfile` rechaza con `413` los cuerpos de más de 256 KB. FastAPI los lee enteros antes de validar el token, así que sin ese tope un pedido sin cuenta puede agotar la memoria de la VM. Para aplicarlo en una VM ya desplegada hay que copiar el `Caddyfile` y reiniciar Caddy:

```bash
scp Caddyfile <usuario>@<IP_VM>:~/itertrack/   # desde tu máquina
docker compose restart caddy                    # en la VM

# Verificación: tiene que responder 413
head -c 1000000 /dev/zero | curl -s -o /dev/null -w '%{http_code}\n' \
  -H 'Content-Type: application/json' --data-binary @- https://TU_DOMINIO/devices/ingest
```

### Límite de intentos

El login se limita por IP + usuario y por IP (`LOGIN_MAX_FAILURES_PER_USER`: 5 fallos por minuto, `LOGIN_MAX_FAILURES_PER_IP`: 20) y el registro por IP (`REGISTER_MAX_PER_HOUR`: 10). Los contadores viven en memoria y se pierden al reiniciar. Con más de un worker o réplica cada proceso contaría por separado, así que escalar exige moverlos a un almacén compartido. El servicio `web` no debe publicar puertos: uvicorn confía en `X-Forwarded-For`, y sólo Caddy puede alcanzarlo.

## 7b. Gateway TCP para equipos Teltonika

El gateway (`python -m source.gateway`) recibe por TCP las posiciones de los
equipos Teltonika FMC125 y las ingresa por la misma lógica que `POST
/devices/ingest`. El FMC125 es el equipo previsto para los camiones; la placa
propia ESP32 queda para más adelante. El gateway es opcional: sin él, la demo
sigue funcionando igual, porque su simulador emite por HTTP. Diseño y decisiones en `odd/tasks/teltonika-gateway.md`.

**Antes de levantarlo** (acciones del responsable del deploy, no de un agente):

1. Desplegar una imagen actual de `main`: ya incluye el gateway y la migración
   `devices.protocol`.
2. Abrir el puerto TCP en el firewall / grupo de seguridad de la VM
   (`GATEWAY_PORT`, por defecto `5027`). Si se puede, restringir el origen al
   rango de IPs del operador de las SIM.
3. Revisar en el `.env` los límites `GATEWAY_*` (ver `.env.example`) y sumar
   `gateway` a `COMPOSE_PROFILES` (en la demo, `COMPOSE_PROFILES=demo,gateway`)
   para que las actualizaciones también lo recreen.

```bash
# En la VM
docker compose --profile gateway up -d gateway
docker compose logs -f gateway     # "Gateway Teltonika escuchando en ..."
```

**Alta de un equipo.** El identificador es el IMEI de 15 dígitos del equipo
(impreso en su etiqueta) y el protocolo `teltonika`:

```bash
docker compose exec web python scripts/provision_device.py --identifier <IMEI> --truck-id <id_camion> --protocol teltonika
# o POST /devices con {"identifier": "<IMEI>", "truck_id": N, "protocol": "teltonika"}
```

**Configuración del equipo** (Teltonika Configurator, por USB o Bluetooth):
en *GPRS*, el APN de la SIM (lo da el operador) y, en *Server Settings*, el
dominio público del despliegue (`<DOMINIO>`), el puerto del gateway y protocolo
**TCP**; en *System*, *Data Protocol* **Codec 8** o **Codec 8 Extended**. En
*Records Settings*, *Sort by* **Oldest**: tras un corte de señal el equipo manda
primero lo más viejo. Con *Newest*, la salida de una parada puede quedar más tarde
que la real y otra visitada durante el corte puede no marcarse.

**Verificación:**

- [ ] `docker compose logs gateway` no muestra «IMEI desconocido» para el equipo.
- [ ] El camión aparece en el mapa y se mueve.
- [ ] `GET /alerts` no muestra `tcp_rejected` ni `no_gps_fix` sostenidos.
  `no_gps_fix` al arrancar en interiores es normal: el equipo aún no tiene fix.

Sin cifrado en esta versión y el IMEI no es secreto: los límites del gateway y
la restricción de origen en el firewall son la defensa. Una SIM con APN privado
evita exponer el puerto a internet.

**Simular sin hardware:**
`env/bin/python scripts/simulate_trucks.py --transport teltonika --gateway-host <host> --force`.
`--force` hace falta si el camión ya tiene el dispositivo simulado HTTP.

## 7c. MCP remoto (consultas desde una IA)

Apagado por defecto. Permite que cada persona conecte una aplicación de IA a su cuenta, en sólo lectura ([`MCP.md`](./MCP.md)).

| Variable (`.env`) | Valor |
|---|---|
| `MCP_PUBLIC_URL` | Origen público exacto: `https://<dominio>`, en minúsculas y sin barra final ni ruta. Vacío lo apaga; un valor inválido impide arrancar |
| `MCP_INCLUDE_NAMES` | `true` agrega chofer y destinatario a lo que recibe el proveedor de la IA. Por defecto `false` |

```bash
docker compose up -d web

# Verificación: 401 y la cabecera con la dirección de los metadatos
curl -si -X POST https://<dominio>/mcp | grep -iE '^HTTP|www-authenticate'
curl -fsS https://<dominio>/.well-known/oauth-authorization-server
```

- El dominio tiene que ser el mismo que sirve Caddy: con otro `Host`, `/mcp` responde `421`. Cambiarlo obliga a todos a conectar de nuevo.
- Encendido suma unos 28 MB de memoria al servicio `web`; apagado no suma.
- Los límites (por IP, 60 registros por hora, 60 autorizaciones y 120 canjes por minuto; por permiso, 60 consultas por minuto) viven en memoria, como los del login.
- El log de accesos de uvicorn muestra la dirección completa de `/oauth/authorize` y `/autorizar`, con la solicitud firmada. Vence a los 10 minutos y no da acceso a datos, pero el log no se comparte.

## 7d. «Continuar con Google»

Apagado por defecto. Deja entrar con Google a cuentas que **ya existen** y que lo vincularon desde Ajustes; no crea usuarios. Diseño en `odd/tasks/google-login.md`.

| Variable (`.env`) | Valor |
|---|---|
| `GOOGLE_CLIENT_ID` | El del cliente OAuth «Web application» |
| `GOOGLE_CLIENT_SECRET` | Su secreto; sólo en el `.env` del servidor |
| `GOOGLE_PUBLIC_URL` | Origen público exacto: `https://<dominio>`, en minúsculas y sin barra final ni ruta |

Las tres van juntas: con las tres vacías queda apagado y con sólo alguna la app **no arranca**.

**Crear el cliente en Google Cloud Console** (lo hace el responsable del deploy, con su cuenta). Los nombres de pantalla están en inglés, como en la documentación oficial, y Google puede cambiarlos.

> Si en algún paso Google pide una tarjeta o activar la facturación, **parar ahí** y decidir antes de seguir. No encontramos una página oficial que garantice que esto no tiene costo.

1. Entrar a [Google Cloud Console](https://console.cloud.google.com/) y crear o elegir un proyecto.
2. Abrir **Google Auth Platform**. Si dice que no está configurada, **Get Started**:
   *App Information* (nombre de la app y email de soporte), **Next**; *Audience*: **External**, **Next**; *Contact Information*, **Next**; aceptar la política de datos, **Continue** y **Create**.
3. En **Data Access → Add or Remove Scopes**, sólo `openid` y el de email (`.../auth/userinfo.email`): la app no pide nada más. Tienen que quedar en la lista de permisos no sensibles.
4. En **Clients → Create client**, tipo **Web application**. En *Authorized redirect URIs* cargar exactamente:
   ```
   https://<dominio>/auth/google/callback
   ```
   No hace falta ningún *Authorized JavaScript origin*. Google exige `https` (salvo `localhost`) y no admite una IP como host.
5. Copiar el ID y el secreto **en el momento**: el secreto se muestra una sola vez. Van al `.env` del servidor, nunca al repositorio ni a un chat.
6. En **Audience**, **Publish app** para pasar de *Testing* a *In production*. Google puede pedir la verificación de marca para mostrar el nombre y el logo en su pantalla.

**Encender**

```bash
# En la VM, con la imagen que incluye la migración de `users.google_sub`
docker compose up -d web

# Verificación: `google.enabled` en true y una redirección a accounts.google.com
curl -fsS https://<dominio>/config
curl -s -o /dev/null -D - https://<dominio>/auth/google/start | grep -i '^location'
```

Después, cada persona entra con su contraseña, va a **Ajustes → Google → Vincular Google** y desde ahí puede usar «Continuar con Google».

- La gente tiene que entrar por el mismo dominio de `GOOGLE_PUBLIC_URL`: desde otro, la vuelta de Google termina en «El intento venció».
- El log de accesos de uvicorn guarda `/auth/google/callback?[oculto]`, sin el código. Si se agrega log de accesos en Caddy, hay que ocultar esa consulta también ahí.
- Para probar en local: la app compilada en `http://localhost:8000`, con `GOOGLE_PUBLIC_URL=http://localhost:8000` y esa dirección de retorno en el cliente. En el servidor de Vite el botón no aparece, porque simula `/config`.
- Apagarlo (las tres vacías) no borra las vinculaciones ni deja a nadie afuera: todos conservan su contraseña.

## 8. Rollback

```bash
docker compose down          # conserva pgdata, caddy_data y caddy_config
# En la demo: itertrack-demo. En el producto: itertrack
IMAGE=ghcr.io/octa-afk/itertrack-demo:sha-<commit corto> docker compose up -d
```

Para que el cambio persista, fijá ese tag en `IMAGE` del `.env`. Si la versión nueva agregó una migración, la imagen anterior no arranca: `alembic upgrade head` no reconoce la revisión de la base. En ese caso, antes de volver hay que hacer el `downgrade` con la imagen nueva o restaurar un backup.

`docker compose down -v` **borra los volúmenes**, incluida la base. No usarlo salvo que quieras empezar de cero.

## 9. Mudarse a otro host

1. `docker compose down` en el host viejo.
2. Copiar `docker-compose.yml`, `Caddyfile`, `.env` y el dump de la base.
3. `docker compose up -d` en el host nuevo.
4. Restaurar el dump.
5. Cambiar el registro `A` del dominio al IP nuevo.

## 10. Costos y vencimiento

| Concepto | Costo |
|---|---|
| VM `Standard_B2ats_v2` (12 meses, 750 h/mes) | USD 0 |
| Dominio `.me` (Namecheap, 1 año) | USD 0 |
| GHCR (imagen pública) | USD 0 |
| **Total año 1** | **USD 0** |

Al vencer los 12 meses: renovar la suscripción de estudiante, o mover el mismo `compose` a un VPS de ~USD 5/mes.

**Límite real:** la VM tiene 1 GB de RAM. Alcanza para los cuatro servicios (~500 MB) pero no para construir la imagen, por eso el build ocurre en GitHub Actions y la VM solo hace `pull`.

## 11. Qué nunca va al repositorio

| Variable | Pública |
|---|---|
| `DEMO_MODE` | ✅ Sí, es `true` en la demo y `false` en un cliente |
| `DEMO_USERNAME`, `DEMO_PASSWORD` | ✅ Sí, es la cuenta `member` de solo lectura que `GET /config` publica para el botón de la demo |
| `DEMO_MEMBER_PASSWORD` | ✅ Sí, está en el ejemplo (`DEMO_PASSWORD` tiene el mismo valor) |
| `DEMO_ADMIN_USERNAME`, `DEMO_ADMIN_PASSWORD` | ❌ Nunca. Son del seed y la operación; con el admin público cualquiera podía borrar el historial o desactivar camiones |
| `PLATFORM_ADMIN_PASSWORD` | ❌ Nunca |
| `SECRET_KEY` | ❌ Nunca |
| `POSTGRES_PASSWORD` | ❌ Nunca |
| `ADMIN_API_PASSWORD` | ❌ Nunca. Es la misma clave que `DEMO_ADMIN_PASSWORD` |
| `GOOGLE_CLIENT_SECRET` | ❌ Nunca |
