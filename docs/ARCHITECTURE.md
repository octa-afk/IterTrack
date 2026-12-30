# Arquitectura — IterTrack

Documento técnico del sistema. Explica cómo se compone, cómo fluye un dato desde el vehículo hasta la pantalla y por qué las decisiones están tomadas así.

---

## 1. Visión general

IterTrack es una API REST que centraliza telemetría de vehículos, administra los envíos tercerizados que esos vehículos reparten y lo expone a un cliente web y, si se activa, a aplicaciones de IA (MCP). Tiene cinco responsabilidades:

1. **Recibir** lecturas GPS autenticadas por dispositivo, por HTTP o por TCP (Teltonika).
2. **Persistir** cada lectura con su historial y auditar lo que se rechaza.
3. **Exponer** el estado actual, el recorrido, el progreso y los reportes de cada vehículo.
4. **Planificar** viajes con paradas y resolver direcciones a coordenadas.
5. **Aislar** los datos de cada organización cliente.

```mermaid
flowchart LR
    D["Simulador / equipo HTTP"] -->|"POST /devices/ingest (token)"| A["API FastAPI"]
    T["Teltonika FMC125"] -->|"TCP, Codec 8/8E (IMEI)"| GW["Gateway"]
    A --> V["Validación Pydantic"]
    GW --> V
    V -->|"aceptado"| P[("PostgreSQL")]
    V -->|"rechazado"| R["Alerta de ingesta"]
    R --> P
    P --> G["Avanza el viaje del camión"]
    U["Cliente web"] -->|"GET flota, viajes, reportes (JWT)"| A
    A --> U
    IA["Aplicación de IA"] -.->|"MCP de sólo lectura (OAuth)"| A
    S["Geocoder / Router"] -.->|"proveedor opcional"| A
```

El equipo previsto para los camiones es, por ahora, un **Teltonika FMC125**; la placa propia con **ESP32** queda para más adelante y usaría el camino HTTP. El simulador también usa HTTP por defecto.

**Sin MQTT, por ahora.** No hay broker ni colas: todo pasa por HTTP(S), salvo el FMC125, que habla TCP con el gateway porque su protocolo no es HTTP.

## 2. Componentes

| Componente | Responsabilidad |
|---|---|
| **Router de tracking** | Alta de vehículo, activación, transferencia entre organizaciones, foto de la flota en vivo, consulta de ubicación y de historial. |
| **Router de ingesta de dispositivos** | `POST /devices/ingest` (lote de puntos con token de equipo) y la administración del ciclo de vida del dispositivo. |
| **Gateway Teltonika** (`source/gateway/`) | Proceso aparte (`python -m source.gateway`) que recibe TCP, decodifica Codec 8/8E y usa la misma lógica de ingesta. |
| **Router de alertas** | Lectura de alertas abiertas y cierre manual. Agrupa los rechazos de ingesta. |
| **Router de autenticación** | Registro con código de invitación, login (OAuth2 password flow), emisión y verificación de JWT, perfil y cierre de sesiones. |
| **Router de Google** (`source/services/google_login.py`) | «Continuar con Google» para cuentas existentes que lo vincularon. Opcional. |
| **Router de organizaciones** | Alta de organizaciones, invitaciones rotables, integrantes y ajustes de la flota (velocidad máxima y umbrales de estado). Alcance de `platform_admin` / `org_admin`. |
| **Router de destinos y viajes** | Dadores de carga, depósitos, viajes, paradas, resolución manual de destinos y ruta por calles. |
| **Router de reportes** | Posiciones, recorridos, detenciones, excesos de velocidad, resumen y registros por período, en JSON o CSV. |
| **MCP remoto** (`source/mcp/`, `source/services/oauth.py`) | Ocho herramientas de sólo lectura para aplicaciones de IA, con permiso OAuth 2.1. Opcional. |
| **Progreso de viaje** | Módulo de dominio que traduce cada punto de telemetría en avance de paradas. No es un router. |
| **Geocoder** | Dirección → coordenada, detrás de una interfaz inyectable. |
| **Router de ruteo** | Geometría por calles entre dos puntos, detrás de una interfaz inyectable. |
| **Capa de esquemas (Pydantic)** | Validación de entrada y serialización de salida. Es el límite de confianza del sistema. |
| **Capa de modelos (SQLAlchemy 2.0)** | Persistencia tipada. Sin lógica HTTP dentro del modelo. |
| **Capa de configuración** | Variables de entorno tipadas (conexión, secreto JWT, proveedores, modo demo). |
| **Panel web (SPA)** | Aplicación React 19 + TypeScript + Vite compilada a `frontend/dist` y servida por FastAPI. Mapa con Leaflet y MapLibre. Consume la API con Bearer JWT. |

La separación es deliberada: un endpoint no construye SQL y un modelo no sabe que existe HTTP. Eso permite cambiar la capa de persistencia o el cliente sin tocar la lógica de negocio. Los dos proveedores externos (geocodificación y ruteo) están detrás de interfaces por la misma razón: el dominio de viajes no sabe si detrás hay Nominatim, OSRM o nada.

## 3. Flujo de ingesta

El hardware **no usa credenciales humanas**. Cada dispositivo se aprovisiona asignado a un camión y recibe un token que se muestra una sola vez; la base guarda únicamente su hash SHA-256. Hay dos entradas de telemetría y ambas terminan en `ingest_points` (`source/services/devices.py`): `POST /devices/ingest` con `Authorization: Bearer <token de dispositivo>`, que se describe acá, y el gateway TCP de los equipos Teltonika (sección 3.2).

El contrato está versionado: `DeviceIngestBatch.v` es `1` por defecto para mantener compatibilidad con emisores existentes y solo acepta el valor `1`; una versión desconocida se rechaza con `422`. Un lote lleva entre 1 y 100 puntos. Cada `recorded_at` es obligatorio, debe incluir zona horaria, no puede estar más de 60 segundos en el futuro y se normaliza a UTC. El rumbo acepta `360` como representación equivalente al norte y lo normaliza a `0`.

```mermaid
sequenceDiagram
    participant D as Dispositivo
    participant A as API
    participant V as Validación
    participant DB as PostgreSQL
    participant AL as Alertas

    D->>A: POST /devices/ingest (lote + token)
    A->>A: Resuelve el equipo por hash del token
    A->>A: Verifica que esté activo
    loop Por cada punto del lote
        A->>V: Valida rangos (lat, long), rumbo y timestamp
        A->>DB: Busca la asignación vigente en recorded_at
        alt Punto inválido, sin asignación o camión inactivo
            V->>DB: Guarda RejectedIngestPoint con su evidencia
            V->>AL: Abre o reutiliza la alerta abierta (dispositivo, problema)
        else Punto válido
            V->>DB: Inserta el punto de tracking
        end
    end
    A->>DB: Avanza el viaje abierto con los puntos nuevos, por recorded_at
    A-->>D: 200 con el resultado de cada punto
```

**El lote es parcial, no atómico.** Cada punto se valida por separado y la respuesta trae un resultado por `sequence` con su estado, su motivo y si fue una repetición. Un punto inválido no descarta los válidos del mismo lote: perder lecturas buenas por una mala sería peor que el problema que la validación intenta evitar. El `batch_id` permite reenviar y detectar repeticiones sin duplicar puntos ni rechazos.

**Por qué validar en el borde:** el origen de los datos es un dispositivo en la calle. Puede mandar coordenadas imposibles, rumbo negativo o un timestamp del futuro. Si eso entra a la base, el mapa y cualquier estadística posterior quedan contaminados. La validación de rangos vive en el esquema, no en el endpoint, para que sea imposible saltearla.

**Por qué auditar lo rechazado.** Un punto descartado en silencio es un camión que desaparece del mapa y nadie sabe por qué. Cada rechazo queda persistido con su payload y su motivo, y se agrupa en una **alerta** por `(dispositivo, tipo de problema)`: un equipo mal aprovisionado rechaza en cada lote, y una alerta con veinte ocurrencias dice más que veinte alertas sueltas. Si la alerta se cierra y el problema vuelve, la nueva queda enlazada con la anterior, así se distingue una reincidencia de un problema nuevo. La organización se copia del dispositivo, de modo que una alerta de "sin asignación" también queda acotada al tenant.

### 3.1 Lectura en vivo

El panel lee la flota con `GET /trucks/live`: un solo pedido devuelve cada camión de la organización con su último punto medido, en vez de un pedido por camión en cada latido. El estado lo calcula el servidor con su reloj, para que no dependa de la hora de la computadora de quien mira:

| Estado | Condición (se evalúa en este orden) |
|---|---|
| `stop` | Nunca reportó o el último punto tiene más de `stale_after_min` (10 minutos por defecto) |
| `alert` | Supera `speed_limit_kmh` (90 km/h por defecto) |
| `idle` | Menos de `idle_below_kmh` (3 km/h por defecto) |
| `move` | El resto |

Los tres umbrales son de cada organización: los lee cualquier integrante y los cambia su `org_admin` (`/organizations/{id}/settings`).

En el cliente, el polling es único por recurso: nunca hay dos pedidos superpuestos y se pausa con la pestaña oculta. El viaje abierto y la ruta del camión seleccionado se comparten entre el mapa y el panel; la ruta se vuelve a pedir cuando cambian las paradas o el camión se aleja más de 120 m del trazo.

### 3.2 Gateway Teltonika (TCP)

El FMC125 no habla HTTP: abre una conexión TCP, se identifica con su **IMEI** y manda paquetes binarios Codec 8 u 8 Extended.

- Sólo entran equipos activos con `devices.protocol = 'teltonika'` cuyo `identifier` es ese IMEI. El IMEI no es secreto, así que hay límites de tamaño, inactividad y conexiones (`GATEWAY_*`). El tráfico va sin cifrar.
- El `batch_id` y el `sequence` se derivan de la hora del registro: un paquete reenviado no se duplica.
- Un registro sin posición GPS se rechaza como `no_gps_fix`; un IMEI revocado o de otro protocolo queda como alerta `tcp_rejected`.
- El ACK se envía después del commit e incluye los rechazados. Si la base falla no hay ACK y el equipo reenvía. Por eso conviene asignar el camión **antes** de encender el equipo: lo confirmado no vuelve.

En `docker-compose.yml` es el servicio `gateway`, detrás del profile del mismo nombre. Está probado con el simulador (`--transport teltonika`); falta la prueba con un equipo real. Diseño en `odd/tasks/teltonika-gateway.md`.

## 4. Autenticación y autorización

El sistema tiene **dos credenciales distintas, con ciclos de vida distintos**: JWT de usuario para humanos y credencial por equipo para hardware (token opaco por HTTP, IMEI habilitado por TCP). Mezclarlas significaría que un equipo en la calle puede emitir un token de administrador, o que rotar el token de un camión invalida sesiones de personas.

### 4.1 Usuarios

OAuth2 password flow con JWT firmado en HS256.

```mermaid
sequenceDiagram
    participant U as Usuario
    participant A as /auth
    participant DB as PostgreSQL

    U->>A: POST /auth/login (usuario + contraseña)
    A->>DB: Busca usuario y verifica hash bcrypt
    alt Credenciales inválidas
        A-->>U: 401
    else Credenciales válidas
        A->>A: Firma JWT con expiración
        A-->>U: access_token
        U->>A: GET /trucks (Authorization: Bearer <token>)
        A->>A: Valida firma y expiración
        A-->>U: Datos de su organización
    end
```

Decisiones asociadas:

- **JWT en lugar de sesión en servidor.** El servidor no guarda sesiones: el token lleva la identidad y su vencimiento, y cada pedido sólo lo contrasta con el usuario (habilitado y con la misma versión de tokens).
- **Contraseñas con bcrypt.** Nunca se persiste ni se loguea la contraseña en claro.
- **El hash nunca sale del backend.** Los endpoints responden con un esquema de salida que no incluye el campo de contraseña.
- **Perfil propio.** Cada usuario edita su nombre y email (`PATCH /auth/me`) y cambia su contraseña (`POST /auth/me/password`, con la actual). La cuenta pública de la demo es de solo lectura. Cambiar la contraseña cierra las demás sesiones: el JWT lleva la versión de tokens del usuario (`ver`) y uno de otra versión deja de servir. `POST /auth/me/sessions/revoke` hace lo mismo sin cambiar la contraseña.
- **Reasignar un camión no traspasa su historial.** `trucks.organization_since` y `devices.organization_since` marcan desde cuándo son de la organización actual, que no ve nada anterior; los viajes abiertos de la empresa anterior se cancelan.
- **Cabeceras de seguridad** (`source/services/security_headers.py`): CSP, HSTS, anti-iframe. Un host externo nuevo en el frontend tiene que agregarse a la CSP o el navegador lo bloquea.
- **«Continuar con Google» (opcional).** Sólo entra a cuentas existentes que lo vincularon desde Ajustes, con sesión y contraseña actual; nunca crea usuarios. La identidad es `users.google_sub`, no el email. Se enciende con `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` y `GOOGLE_PUBLIC_URL` juntas; si no, `/auth/google/*` responde `404`. El JWT nunca viaja en una URL. Detalle en `odd/tasks/google-login.md`.
- **Límite de intentos en login y registro.** Tras 5 fallos por minuto para la misma IP + usuario, o 20 por IP, `POST /auth/login` responde `429` con `Retry-After` antes de gastar bcrypt. Solo cuentan los fallos, para no trabar la cuenta demo compartida. `POST /auth/register` admite 10 intentos por hora por IP. Es una ventana deslizante en memoria (`source/services/rate_limit.py`): alcanza con un solo proceso de uvicorn, que es como se despliega hoy. Con varios workers o réplicas cada uno contaría por separado y habría que moverlo a un almacén compartido. Los umbrales se ajustan con `LOGIN_MAX_FAILURES_PER_USER`, `LOGIN_MAX_FAILURES_PER_IP` y `REGISTER_MAX_PER_HOUR`.
- **Todas las operaciones requieren token.** No hay endpoints de lectura abiertos: la flota de un cliente no es información pública.
- **El registro no crea organizaciones.** Exige un `invitation_code` de una organización con invitación activa; un código revocado o vencido responde `400`.
- **El alcance del rol es explícito, no inferido del nombre.** `User.role` solo admite `platform_admin`, `org_admin` o `member`, con un `CHECK CONSTRAINT` que lo impone en la base. Tres dependencias nombran el alcance exigido (`require_platform_admin`, `require_org_admin`, `require_org_admin_or_platform`), así ningún endpoint nuevo hereda un "admin" ambiguo.

### 4.2 Dispositivos

- El token en claro existe una sola vez, en la respuesta que lo crea o lo rota. Rotarlo invalida el anterior **al instante** porque la verificación compara hashes, no un estado en memoria. Un equipo Teltonika no usa ese token: se corta revocándolo.
- Revocar un equipo lo desactiva y cierra su asignación abierta, liberando el camión.
- `Device.protocol` (`http` o `teltonika`) fija por dónde puede reportar; para `teltonika` el identificador tiene que ser un IMEI de 15 dígitos.
- Dos índices únicos parciales garantizan **una sola asignación abierta por equipo y por camión**. Sin eso, un doble clic en la consola deja dos equipos reportando al mismo vehículo y el historial se vuelve ininterpretable.

### 4.3 Aplicaciones de IA (MCP)

Con `MCP_PUBLIC_URL` definido, `/mcp` ofrece ocho herramientas de **sólo lectura**; vacío, `/mcp` y `/oauth/*` responden `404`. Cada persona autoriza a la aplicación en `/autorizar` (OAuth 2.1 con PKCE) y la desconecta desde Ajustes.

- Los códigos y tokens son opacos y se guardan como hash; no sirven en la API, ni el JWT de sesión sirve en `/mcp`.
- Las herramientas no tocan la base: consultan la propia API por `GET`, en memoria, con un JWT interno de 60 segundos que `get_current_user` rechaza en cualquier otro método. Así heredan el aislamiento por organización.
- `platform_admin` no puede conectar aplicaciones. Cerrar las sesiones o cambiar la contraseña también corta los permisos.

Uso en `docs/MCP.md`; diseño en `odd/tasks/mcp-oauth.md`.

## 5. Aislamiento entre organizaciones

Cada vehículo, dispositivo, alerta, viaje y dador de carga pertenece a una organización, y cada usuario pertenece a una. El filtrado no se delega al cliente:

- Los listados se construyen filtrando por la organización del usuario autenticado.
- Las operaciones sobre un recurso existente verifican pertenencia **antes** de actuar; un ID válido de otra organización se responde `404`, no `403`, para no revelar que existe.
- Un camión nuevo se asigna a la organización del usuario que lo crea. El alta en nombre de otra empresa es una ruta distinta (`POST /organizations/{id}/trucks`), exclusiva de `platform_admin`.
- `Device.organization_id` se toma del camión al aprovisionar, para no recorrer asignaciones en cada lectura. Cuando un camión cambia de organización, sus dispositivos con asignación abierta se mueven con él: sin eso, el tenant anterior conservaba un equipo que ya no le pertenecía.
- Las alertas copian la organización del dispositivo. Una alerta generada por un equipo sin asignación sigue acotada en vez de volverse global. La patente que muestran es la del camión donde el equipo está hoy, y sólo si es de esa misma organización.
- El `platform_admin` es el único rol que puede leer datos de todas las organizaciones: organizaciones, dispositivos, alertas y reportes. `GET /trucks`, `/trucks/live` y los viajes le muestran sólo su propia organización.

La regla es simple: *el cliente nunca elige qué organización consulta; el token ya lo determina, y el rol determina hasta dónde llega.*

## 6. Modelo de datos (conceptual)

```mermaid
erDiagram
    ORGANIZATION ||--o{ USER : "tiene"
    ORGANIZATION ||--o{ TRUCK : "tiene"
    ORGANIZATION ||--o{ CHARGER : "opera"
    ORGANIZATION ||--o{ DEPOT : "opera"
    TRUCK ||--o{ TRACKING_POINT : "registra"
    TRUCK ||--o{ DEVICE_ASSIGNMENT : "recibe"
    DEVICE ||--o{ DEVICE_ASSIGNMENT : "asignado"
    DEVICE ||--o{ INGESTED_POINT : "aceptado"
    DEVICE ||--o{ REJECTED_INGEST_POINT : "rechazado"
    DEVICE ||--o{ ALERT : "genera"
    ALERT ||--o{ ALERT_OCCURRENCE : "evidencia"
    CHARGER ||--o{ TRIP : "encarga"
    TRUCK ||--o{ TRIP : "realiza"
    DEPOT ||--o{ TRIP : "origen"
    TRIP ||--o{ TRIP_STOP : "tiene"
    ORGANIZATION ||--o{ ADDRESS_CACHE : "resuelve"
    USER ||--o{ OAUTH_GRANT : "autoriza"
    OAUTH_CLIENT ||--o{ OAUTH_GRANT : "recibe"
    OAUTH_GRANT ||--o{ OAUTH_TOKEN : "emite"

    TRUCK {
        int id
        string plate
        bool active
        int organization_id
        datetime organization_since
    }
    DEVICE {
        int id
        string identifier
        string protocol
        bool active
    }
    TRACKING_POINT {
        int id
        float lat
        float long
        float speed
        float heading
        datetime recorded_at
        datetime received_at
    }
    TRIP {
        int id
        string status
        datetime departure_at
        string driver_name
        string external_ref
    }
    TRIP_STOP {
        int id
        int seq
        string address
        float lat
        float lng
        string status
        string geo_source
        bool needs_review
        datetime arrived_at
        datetime departed_at
    }
```

Cada punto guarda dos marcas de tiempo: cuándo se midió y cuándo se recibió. Separarlas permite detectar lecturas que llegaron tarde o fuera de orden, algo inevitable en un dispositivo que pierde señal.

## 7. Viajes y destinos

Un **dador de carga** (`charger`) es la empresa que terceriza el envío. Es una dimensión de la organización, no un inquilino: no tiene login ni invitaciones.

Un **viaje** (`trip`) une dador, fecha de salida, camión y chofer. El chofer va en el viaje y no en el camión porque en tercerización el mismo vehículo rota de conductor según el envío. `departure_at` es una fecha con hora y zona: "salir a las 07:30" no entra en un `date`, y sin zona la salida se corre tres horas. Se guarda en UTC, y `GET /trips` puede filtrar por ella con `from` y `to`. `external_ref` es idempotente por organización: un envío reenviado responde `409` en lugar de duplicarse.

### 7.1 Direcciones y coordenadas

**La coordenada es la fuente de verdad; la dirección es texto para mostrar.** Una dirección se resuelve una sola vez y se guarda en `address_cache` con clave normalizada (sin acentos, minúsculas, espacios colapsados): "Av. Colón 1234" y "AV COLON 1234" tienen que pegarle a la misma fila, o la caché se llena de duplicados y cada importación vuelve a consultar al proveedor.

Lo que el geocoder no encuentra queda con `needs_review=true` y aparece en `GET /destinations/pending`. **No se inventa un centroide**: un pin equivocado manda al chofer al lugar incorrecto, y eso es peor que una dirección pendiente. El pin manual (`PATCH /trips/{id}/stops/{stop_id}`) resuelve el destino y escribe la caché dejando registrado qué usuario lo hizo. Mientras se escribe un destino, `GET /destinations/suggest` ofrece lugares reales; al elegir uno, la parada ya viaja con su coordenada.

### 7.2 Ruta por calles

`GET /trips/{id}/route` devuelve la geometría, la distancia y la duración del tramo hasta **la próxima parada** del viaje. Arranca en la última posición medida del camión (o en el depósito si nunca reportó) y apunta a la primera parada `pending` con coordenada, en orden de `seq`. El viaje es secuencial: no se dibuja el atajo a una parada posterior, porque mostrar ese atajo haría creer que se salteó una entrega.

Los códigos de error son parte del contrato: `409` si no hay origen o no quedan paradas ubicadas, `503` si el proveedor no está configurado, `502` si el proveedor falló. Sin proveedor, el mapa dibuja una recta punteada; nunca se inventa geometría.

Un viaje abierto se puede editar (`org_admin`): agregar una parada al final, reordenar las pendientes o quitar una. Sobre un viaje cerrado responde `409`. La edición y el progreso automático bloquean la misma fila del viaje, así no se pisan.

### 7.3 Progreso automático

Cada punto nuevo aceptado por la ingesta mueve el viaje abierto del camión, **siempre en orden**. Sólo se evalúa una parada, la que ya está `arrived` o, si no hay, la primera `pending` con coordenada; así pasar cerca de la tercera antes de llegar a la primera no marca nada.

| Evento | Efecto |
|---|---|
| Entra al radio del depósito (`depots.radius_m`) | Viaje `planned` → `in_progress` |
| Entra a 120 m de la parada, no antes de la última salida del viaje | Parada `pending` → `arrived`, con la hora en `arrived_at`; si el viaje seguía `planned`, pasa a `in_progress` |
| Un punto atrasado dentro de esos 120 m, anterior a `arrived_at` | `arrived_at` se adelanta a esa hora |
| Sale de esos 120 m, después de `arrived_at` | Parada `arrived` → `delivered`, con la hora en `departed_at` |
| Todas las paradas `delivered` | Viaje `in_progress` → `done` |

Los 120 m no son arbitrarios: un destino es una dirección, no un punto, y ese radio cubre la vereda de enfrente, el error del GPS y que el camión estacione en la esquina. Una parada sin coordenada se saltea y mantiene el viaje abierto: darla por entregada sería inventar la entrega. La transacción es del llamador; el módulo de progreso no hace `commit`.

**Los puntos pueden llegar tarde.** Un equipo que recupera la señal manda lo que guardó, a veces después de su posición actual. Por eso decide la hora de medición y no la de llegada: los puntos de un mismo envío se aplican del más viejo al más nuevo, y uno medido antes de que se creara el viaje no lo toca.

**Límite aceptado.** Si los puntos vienen en envíos separados del más nuevo al más viejo, la hora de salida puede quedar más tarde que la real, y una segunda parada visitada en el mismo corte puede no marcarse. Corregirlo exigiría recalcular el viaje desde el historial. Se evita configurando el equipo para que mande primero lo más viejo ([`DEPLOYMENT.md`](./DEPLOYMENT.md), sección 7b).

La **elegibilidad** de un camión no usa el radio del depósito: está disponible si está activo y no tiene viaje en `planned` o `in_progress`.

### 7.4 Reportes

`GET /reports/positions`, `/drives`, `/stops`, `/speeding`, `/summary` y `/logs` se calculan al pedirlos sobre lo que guardó la ingesta, sin tablas propias. Aceptan un período de hasta 31 días y `format=csv`, pensado para Excel en español. Los recorridos y detenciones salen de la velocidad informada y de los umbrales de la organización; un corte de señal parte el tramo. Un exceso de velocidad son al menos 3 puntos y 20 segundos seguidos sobre el límite actual de la organización, para no contar un salto aislado del GPS. Una detención o un exceso que llega hasta un último reporte reciente, en un período que llega hasta ahora, se marca como en curso (`ongoing`, sólo en el JSON). Un recorrido que termina porque el equipo dejó de reportar lleva `ended_no_data` (sólo en el JSON): no se sabe si el camión paró o siguió. Si hay demasiados puntos responden `422` en lugar de truncar, porque un cálculo parcial deformaría los totales. El mensaje crudo de `/logs` sólo lo recibe `platform_admin`.

## 8. Decisiones y tradeoffs

**De vanilla a SPA React.** El cliente empezó como HTML y JS sin build tooling. Se migró a React 19 + TypeScript + Vite cuando se cumplieron los criterios definidos de antemano: rutas propias con varias vistas y estado compartido entre ellas (sesión, flota, selección y telemetría). La decisión siguió siendo funcional, no estética: hoy el costo de build se paga porque el panel tiene estado propio que mantener.

La SPA no se commitea compilada. Vite genera `frontend/dist` con assets hasheados, FastAPI los sirve (`/assets`) y devuelve `index.html` en las rutas de la SPA (`/`, `/register`, `/map`, `/fleet`, `/viajes`, `/reportes`, `/ajustes` y `/autorizar`) para que React Router resuelva el resto. Si el build falta, esas rutas responden `503` en lugar de fallar con un traceback: el error queda accionable. Por eso el pipeline de CI compila el frontend antes de correr los tests, y cualquier despliegue debe hacer lo mismo.

**Proveedores externos detrás de una interfaz.** Geocoder y ruteo se inyectan con `Depends(get_geocoder)` y `Depends(get_router)`. Los tests los sobrescriben y nunca salen a la red. El costo de esta indirección es una capa más; el beneficio es que el dominio no depende de la política de uso de un servicio público y cambiarlo no toca ni un endpoint.

**La caché de direcciones no es una optimización, es un requisito.** La política de la instancia pública de Nominatim limita a 1 request por segundo y 4 por minuto para scripts periódicos. Sin caché, importar la cartera de un dador de carga no termina nunca; por eso ese proveedor se autolimita (el otro disponible es Photon, pensado para sugerir) y la caché se escribe también desde el pin manual.

**Simulador como herramienta de primera clase.** No es un script de descarte: reproduce el comportamiento real del hardware, emite por `POST /devices/ingest` (o por el gateway, con `--transport teltonika`) y se usa como reemplazo cuando el dispositivo no está disponible. Sin él, el sistema sólo se probaba con datos inventados.

**Validación estricta en el borde.** Un dato inválido que entra a la base es mucho más caro de corregir que uno rechazado en la puerta. Un rechazo además genera evidencia, no ruido.

**Migraciones versionadas.** El esquema se cambia con Alembic, nunca a mano. Cada migración tiene su `upgrade` y su `downgrade` revisados.

**Endpoint de salud.** `GET /health` devuelve `{"status": "ok"}` sin autenticación para permitir comprobaciones de disponibilidad sin exponer datos de la flota.

**Configuración pública mínima.** `GET /config` solo expone la cuenta de demostración cuando `DEMO_MODE` está encendido, y publica la cuenta `member` de lectura. Las credenciales del administrador de la demo nunca salen del servidor; con el flag apagado no sale ni el nombre de usuario. También informa si el MCP y Google están activos.

**Índices de telemetría.** Los historiales se indexan por camión, momento de medición e identificador, y la ingesta conserva un índice equivalente. El orden descendente de las consultas se expresa en el índice; esto prioriza el acceso al último punto sin cambiar el modelo ni la deduplicación existente.

## 9. Alcance de este documento

El repositorio contiene el backend completo (`source/`), las migraciones (`alembic/`), los tests (`tests/`) y el panel web (`frontend/`); este documento describe su arquitectura. El trabajo sobre la placa propia con ESP32, postergado por ahora, vive en la rama `IterTrack-Hardware` y no forma parte de la API. La hoja de ruta del producto está en `ROADMAP.md` y el runbook operativo en `docs/DEPLOYMENT.md`.

Las decisiones con más detalle y su historial quedan registrados en `odd/tasks/`, un archivo por unidad de trabajo.
