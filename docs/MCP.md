# Conectar una IA a IterTrack (MCP)

IterTrack puede responderle a una aplicación de IA compatible con [MCP](https://modelcontextprotocol.io) preguntas como «¿qué camiones están sin señal?» o «¿cuántos km hizo la flota ayer?». Es **de sólo lectura**: no crea, modifica ni borra nada.

Cada persona conecta su propia cuenta: inicia sesión en IterTrack y acepta en una pantalla de permiso. La aplicación nunca recibe la contraseña.

## Conectar

La dirección es `https://<dominio>/mcp`. También aparece en **Ajustes**, si el servidor lo tiene activado.

**Claude Code**

```bash
claude mcp add --transport http itertrack https://<dominio>/mcp
claude mcp login itertrack
```

**Codex**

```bash
codex mcp add itertrack --url https://<dominio>/mcp
codex mcp login itertrack
```

**Otras aplicaciones:** agregá un servidor MCP remoto (HTTP, *streamable HTTP*) con esa dirección, sin token ni clave. La aplicación tiene que admitir OAuth con registro dinámico de clientes (RFC 7591) y PKCE.

Después se abre el navegador. Antes de aceptar, revisá **a dónde vuelve** el permiso: el nombre lo elige la propia aplicación y no está verificado.

> La sintaxis de los comandos se comprobó con su `--help`. El flujo está probado de forma automática con el cliente oficial de MCP para Python, no con cada aplicación.

Pueden conectar las cuentas `member` y `org_admin`. `platform_admin` no, porque ve los datos de todas las empresas.

## Qué datos salen

Lo que la aplicación consulta **llega al proveedor de la IA que uses**, con las condiciones de ese proveedor.

| Herramienta | Entrega |
|---|---|
| `flota_en_vivo` | Patente, estado, velocidad, posición y último reporte de cada camión |
| `listar_viajes` | Dador de carga, patente, salida, estado, avance y dirección de la próxima parada; se puede filtrar por fecha de salida |
| `detalle_viaje` | Lo mismo de un viaje, con la dirección, el estado, la llegada, la salida y los minutos en cada parada |
| `resumen_flota` | Km, tiempos (en movimiento, detenido y sin datos), velocidades y cantidad de excesos por camión en un período (hasta 31 días), y los totales de la flota |
| `recorridos`, `detenciones` | Tramos con hora, duración y coordenadas; las detenciones dicen si siguen en curso y los recorridos, si terminaron por falta de datos |
| `excesos_velocidad` | Excesos con hora, duración en segundos, velocidad máxima, límite, lugar del pico y si sigue en curso |
| `alertas_equipos` | Equipos GPS con datos o conexiones rechazados, con su identificador (en los Teltonika, el IMEI) y la patente del camión donde están instalados hoy |

La llegada y la salida de una parada las detecta el GPS cuando el camión entra y sale de unos 120 metros: **no son un comprobante de entrega**. En `listar_viajes` las fechas son opcionales: sin ellas trae todos los viajes, y con una sola el otro lado queda abierto.

Un exceso son al menos 20 segundos seguidos (y 3 puntos) por encima del límite; un salto aislado del GPS no cuenta. Se compara con el límite **actual** de la empresa, también para fechas pasadas. Un equipo que reporta cada más de 60 segundos no llega a registrar excesos.

Si una detención o un exceso sigue **en curso**, el fin y la duración llegan hasta el último reporte. Una detención que empezó antes del período consultado figura con el inicio recortado. Mientras un camión no reporta no se sabe si estuvo detenido: ese tiempo aparece como `minutos_sin_datos` en `resumen_flota`.

Un recorrido con `fin_por_falta_de_datos` terminó porque el equipo dejó de reportar: el fin es el último reporte y no se sabe si el camión paró o siguió.

Un camión que dejó de reportar no aparece en `alertas_equipos`, que sólo muestra datos rechazados: está en `flota_en_vivo` como «sin señal».

Sólo se ve la propia empresa. **Nunca salen** las notas de los viajes, las referencias externas, el contacto de los dadores, los emails ni las contraseñas. El chofer y el destinatario salen únicamente si el servidor tiene `MCP_INCLUDE_NAMES=true`.

## Desconectar

- **Una aplicación:** Ajustes → aplicaciones conectadas. Deja de tener acceso en el acto.
- **Todas:** «Cerrar sesión en todos los dispositivos» o cambiar la contraseña.
- Quitarla sólo en la aplicación (`claude mcp remove itertrack`) puede dejar el permiso vigente en IterTrack: desconectala también en Ajustes.

También se corta si se deshabilita la cuenta. Sin uso, el permiso vence a los 30 días. La cuenta pública de la demo puede conectar, pero no ve ni desconecta aplicaciones porque la comparten desconocidos.

## Activarlo en un despliegue

Está apagado por defecto. En el `.env` del servidor:

```bash
MCP_PUBLIC_URL=https://<dominio>
# Opcional: incluir chofer y destinatario.
MCP_INCLUDE_NAMES=false
```

Los detalles están en [`DEPLOYMENT.md`](./DEPLOYMENT.md), sección 7c.

## Limitaciones

- 60 consultas por minuto por aplicación conectada.
- Un cliente que corra dentro de una página web de otro dominio no puede usar `/mcp`: el servidor rechaza ese `Origin`.
- No admite clientes con `client_secret` ni *Client ID Metadata Documents*.
- Las direcciones y nombres los cargan terceros: un texto malintencionado podría confundir a la IA. Como no hay escritura, el daño posible es una respuesta engañosa.

El diseño está en [`odd/tasks/mcp-oauth.md`](../odd/tasks/mcp-oauth.md).
