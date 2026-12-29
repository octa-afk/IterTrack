# MCP remoto de sólo lectura con OAuth 2.1

## Objetivo

Que cualquier aplicación compatible con MCP (Claude, Codex, Antigravity…) consulte la flota de una
persona, con su permiso explícito y sin que nadie le entregue una contraseña. La persona agrega la
dirección `https://<dominio>/mcp`, inicia sesión en IterTrack y acepta.

Fuera de alcance: escritura desde el chat, «Continuar con Google» (hecho después, ver `google-login.md`) y los
*Client ID Metadata Documents*: obligan al servidor a descargar una URL elegida por un tercero y
requieren protección contra SSRF. Por ahora se usa el registro dinámico (RFC 7591).

## Decisiones

1. **Mismo proceso que la API.** El MCP se monta en FastAPI: un despliegue, sin contenedor nuevo en
   una VM de 1 GB. `mcp` pasa a ser dependencia del producto.
2. **Apagado por defecto.** Sin `MCP_PUBLIC_URL`, `/mcp`, `/oauth/*` y sus `.well-known` responden
   `404`. Tiene que ser un origen `https` sin ruta (`http` sólo en localhost); otro valor impide
   arrancar.
3. **Issuer = el origen; endpoints bajo `/oauth`.** `/register` ya es una página de la SPA. RFC 8414
   permite publicar las rutas en los metadatos.
4. **Tokens opacos, guardados como hash SHA-256**, igual que los de los equipos. No sirven en la API
   REST y el JWT de sesión no sirve en `/mcp`.
5. **Clientes públicos con PKCE S256.** No se emite ni se guarda `client_secret`: el registro
   devuelve `token_endpoint_auth_method: none`.
6. **La lectura la impone el servidor.** Las herramientas consultan la propia API en memoria
   (`ASGITransport`) con un JWT interno de 60 s que lleva `solo_lectura`. `get_current_user`
   responde `403` si ese token llega con un método que no sea `GET`. El token nunca sale del proceso.
   Así se reutilizan los filtros por organización que ya están probados.
7. **Roles.** Pueden conectar `member` y `org_admin`. `platform_admin` no: ve todas las empresas.
8. **Cortes inmediatos.** En cada pedido se verifica que el permiso no esté revocado, que el usuario
   siga habilitado, que no sea `platform_admin` y que su `token_version` sea la del momento en que
   aceptó. «Cerrar sesión en todos los dispositivos» también desconecta las aplicaciones.

## Datos (`source/models/oauth.py`, una migración)

- `oauth_clients`: `client_id`, `client_name`, `redirect_uris` (JSON), `created_at`.
- `oauth_grants`: `user_id`, `client_id`, `token_version`, `created_at`, `activated_at`,
  `last_used_at`, `revoked_at`. Es una «aplicación conectada»; se lista sólo si `activated_at`.
- `oauth_codes`: `code_hash`, `grant_id`, `code_challenge`, `redirect_uri`, si vino explícita,
  `resource`, `expires_at` (60 s), `used_at`.
- `oauth_tokens`: `token_hash`, `grant_id`, `kind` (`access` 1 h, `refresh` 30 días), `resource`,
  `expires_at`, `used_at`.

Reglas:
- Canje de código y rotación de refresh son atómicos (`UPDATE … WHERE used_at IS NULL`).
- Un código reutilizado revoca el permiso. Un refresh reutilizado también, salvo dentro de los 60 s
  de la rotación (dos pedidos simultáneos del mismo cliente): ahí sólo responde `invalid_grant`.
- `resource` tiene que ser `<origen>/mcp`; otro valor es `invalid_target`. Ausente vale ése.
- Al registrar un cliente se purgan los que tienen más de 7 días sin ningún permiso, y los códigos y
  tokens vencidos.

## Registro de clientes

- `redirect_uris`: de 1 a 10, hasta 500 caracteres, sin fragmento ni credenciales. `https`; `http`
  sólo en loopback; o un esquema propio de aplicación (`cursor://…`) con host. Nunca `javascript`,
  `data`, `vbscript`, `file`, `blob`, `about`, `ftp`, `ws`, `wss`, `view-source`.
- En loopback el puerto puede variar entre el registro y la autorización (RFC 8252 §7.3); el resto
  se compara exacto.
- `client_name` se limpia de caracteres invisibles y se recorta a 80. Sin nombre: «Aplicación sin nombre».
- Límites por IP (IPv6 agrupado por /64; los clientes web comparten IP de salida): 60 registros por
  hora; `/oauth/authorize` y `/oauth/consent`, 60 por minuto cada uno; `/oauth/token` y `/oauth/revoke`,
  120 por minuto en conjunto. Con un refresco por hora alcanza para unas 7.000 conexiones por IP.
- `code_challenge_method` omitido se toma como `S256` (así lo hace el SDK), no como `plain`. No debilita
  PKCE: el desafío nunca sirve como verificador.

## Contrato con la SPA

`GET /oauth/authorize` válido redirige a `/autorizar?solicitud=<JWT>`: firmado, vence a los 10 min,
con `aud` propio y sin `sub`, para que no pueda usarse como sesión.

Con el `Authorization: Bearer` de la sesión (no hay cookies, así que no hay CSRF):

| Endpoint | Respuesta |
|---|---|
| `GET /oauth/consent?solicitud=` | `{client_name, redirect_host, username, full_name, organization}` |
| `POST /oauth/consent` `{solicitud, aprobar}` | `{redirect_to}`; con `aprobar: false` lleva `error=access_denied` |
| `GET /oauth/applications` | `[{id, client_name, connected_at, last_used_at}]`, más reciente primero |
| `DELETE /oauth/applications/{id}` | `204`; `404` si es ajena |

- `redirect_host`: host de retorno, o «esta computadora» en loopback, o `esquema://host` si es un
  esquema propio.
- Solicitud vencida o inválida: `400`. `platform_admin`: `403` en los cuatro. `404` si el MCP está apagado.
- Cuenta pública de la demo: puede aceptar, pero `/oauth/applications` responde `403`, porque la
  comparten desconocidos.
- `GET /config` suma `mcp: {enabled, url}` (`url` es `null` si está apagado).

## Herramientas

Ocho, de sólo lectura: `flota_en_vivo`, `listar_viajes`, `detalle_viaje`, `resumen_flota`,
`recorridos`, `detenciones`, `excesos_velocidad`, `alertas_equipos`. Notas, referencias externas y
contacto del dador nunca salen; chofer y destinatario sólo con `MCP_INCLUDE_NAMES=true`. Tope de 60
llamadas por minuto por permiso: los reportes recorren hasta 300 000 puntos por camión y 1 000 000
en total.

Son `async`: si corrieran en hilos y además esperaran a un endpoint síncrono del mismo proceso,
podrían agotar el pool de hilos y trabarse entre sí.

## Riesgos que quedan

- Los datos consultados llegan al proveedor de la IA que usa la persona, incluidas direcciones y
  posiciones. La pantalla de permiso lo dice.
- El nombre de la aplicación lo declara ella misma: por eso se muestra a dónde vuelve.
- Una dirección cargada por un tercero puede traer instrucciones para el modelo. Sin escritura, el
  daño posible es una respuesta engañosa.
