# «Continuar con Google»

Entrar a una cuenta **existente** de IterTrack con Google, sin costo. No crea cuentas: el alta
sigue exigiendo invitación, usuario y contraseña.

## Decisiones

1. **Se vincula desde Ajustes, con sesión y contraseña actual.** Nunca por coincidencia de email:
   IterTrack no verifica los emails, y cualquiera podría escribir uno ajeno en su perfil. Se pide la
   contraseña porque vincular agrega una llave permanente: un token robado no tiene que alcanzar.
2. **La identidad es `sub`**, no el email, que puede cambiar. El email de Google se guarda sólo para
   mostrar cuál está vinculada.
3. **OpenID Connect directo contra Google**: `code` + PKCE S256 + `state` + `nonce`, con secreto en
   el servidor. Sin Identity Platform (producto pago) ni scripts de Google en la página (la CSP
   sigue igual). Permisos: `openid email`, nada más. No se guardan tokens de Google.
4. **El JWT de sesión nunca va en una URL.** El callback deja una cookie `HttpOnly` de 60 s y la
   página la cambia por el JWT con un `POST`.
5. **Apagado por defecto.** Se enciende con las tres variables juntas; una configuración parcial
   impide arrancar.
6. La cuenta demo no puede vincular. Los demás roles sí.
7. Todos conservan su contraseña, así que desvincular nunca deja a nadie afuera.
8. Cambiar la contraseña no desvincula Google, pero la pantalla avisa si sigue vinculada: quien haya
   conocido la contraseña pudo vincular la suya.

## Configuración

| Variable | Valor |
|---|---|
| `GOOGLE_CLIENT_ID` | El del cliente OAuth «Aplicación web» |
| `GOOGLE_CLIENT_SECRET` | Su secreto; sólo en el entorno del servidor |
| `GOOGLE_PUBLIC_URL` | Origen público exacto, con las mismas reglas que `MCP_PUBLIC_URL` |

La dirección de retorno autorizada en Google es `<GOOGLE_PUBLIC_URL>/auth/google/callback`.

## Datos

`users.google_sub` (`String(255)`, único, nulo) y `users.google_email` (`String(320)`, nulo). Una
migración. Ninguna respuesta de usuarios o integrantes los incluye.

## API (`source/services/google_login.py`, prefijo `/auth/google`)

Todo responde `404` si está apagado. `GET /config` agrega `google: {enabled}`.

| Endpoint | Qué hace |
|---|---|
| `GET /start` | Crea la cookie de intento (modo `login`) y redirige a Google |
| `POST /link` `{current_password}` | Con sesión. Cookie de intento (modo `link`) y `{url}` para navegar |
| `GET /callback` | Vuelta de Google; siempre redirige a la SPA |
| `POST /session` | Cambia la cookie de resultado por `{access_token, token_type}`; `401` si falta o venció |
| `GET ` (raíz) | Con sesión: `{linked, email}` |
| `DELETE ` (raíz) | Con sesión: desvincula, `204`; `404` si no había nada |

- **Cookie de intento:** JWT firmado con `aud` propio y sin `sub`; lleva `state`, `nonce`,
  `code_verifier`, modo y, al vincular, id y `token_version` de la persona. 10 min, `HttpOnly`,
  `SameSite=Lax`, `Path=/auth/google`, `Secure` si el origen es https. El callback la borra siempre.
- **Cookie de resultado:** igual pero con otro `aud`, id y `token_version`, 60 s, `SameSite=Strict`.
- **`/link`** usa la misma clave y tope de intentos que el cambio de contraseña, `400` si no coincide
  y `403` para la demo.
- **Callback:** compara `state` en tiempo constante **antes** de cualquier pedido a Google, incluso
  si viene `error`; canjea el código; verifica el `id_token` con las claves públicas de Google
  (RS256 fijo, `aud`, `iss` en sus dos formas, `exp`, `nonce`, `sub` no vacío). Vuelve a comprobar
  que la persona siga habilitada y con la misma `token_version`. Un `sub` ya usado por otra cuenta
  no se mueve; la carrera la resuelve el índice único.
- **Vuelta a la SPA:** `/?google=<código>` al entrar y `/ajustes?google=<código>` al vincular.
  Códigos: `ok`, `sin_cuenta`, `deshabilitada`, `ya_usada`, `cancelado`, `vencido`, `error`. Son
  códigos fijos: nunca se repite texto que venga de Google o de la URL.
- **Límites por red** (`client_network`): 30 por minuto para `/start`, `/callback` y `/session`, cada
  uno. Pasado el tope, `/start` y `/callback` vuelven con `error` (son navegaciones) y `/session`
  responde `429`. Pedidos a Google con tope de tiempo. Los logs no llevan códigos, tokens ni el
  secreto: un filtro oculta la consulta de `/callback` en el log de accesos de uvicorn.
- A Google se le pide `prompt=select_account`, para poder elegir la cuenta en un equipo compartido.
- `Cache-Control: no-store` en todas las respuestas.

## Pantallas

- **Login:** botón «Continuar con Google» si `/config` lo habilita. `volver` (flujo de `/autorizar`)
  se guarda en `sessionStorage` antes de salir, porque no entra en una cookie, y al volver se valida
  de nuevo con `rutaDeVuelta`. Con `google=ok` llama a `/session` y entra. `sin_cuenta` explica:
  ingresar con usuario y contraseña y vincular Google en Ajustes. El parámetro se limpia de la URL.
- **Ajustes:** tarjeta «Google» (escritorio y móvil), sólo si está habilitado: vincular pidiendo la
  contraseña, ver el email vinculado y desvincular con confirmación.
- El botón sigue las pautas de marca de Google: logo oficial, colores y texto.

## Fuera de alcance

Alta con Google, exigir Google a una empresa, restringir por dominio, otros proveedores.
