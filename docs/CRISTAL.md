# Receta de cristal (liquid glass)

Material de superficie para **capas que flotan sobre contenido** (mapa, listas que pasan por debajo). Fue aprobado sobre el buscador del mapa móvil y después retirado cuando el móvil volvió a ser opaco; esta nota lo conserva. Estado actual: ver «Dónde se usa» al final.

## Qué es

Cinco rasgos, todos necesarios para que no parezca un simple fondo translúcido:

1. **Tinte bajo** con un toque de blanco (claro) o azul profundo (oscuro): el contenido de atrás se adivina.
2. **Desenfoque fuerte con saturación**: `blur(24px) saturate(170%)`. La saturación evita que lo de atrás se vea lavado.
3. **Sin borde parejo de 1 px**: el borde real es transparente.
4. **Canto especular desigual**: un degradé a 135° recortado a un anillo de ~1,2 px con una máscara. Brilla fuerte arriba a la izquierda y abajo a la derecha, y casi desaparece en el medio, como luz sobre el canto de un vidrio.
5. **Sombras**: una interior tenue (luz arriba, sombra leve abajo) y una exterior suave que despega la pieza del fondo.

## Tokens

Se definen en el contenedor que activa el material (en la prueba, `.m-screen--map[data-cristal]`). `--cg-bg-hoja` es el tinte de las piezas grandes: más cargado, porque bajo texto largo el tinte bajo deja pasar las etiquetas del mapa. En el mapa lo usa también el buscador, para que las dos piezas se vean iguales.

### Claro

```css
--cg-bg: rgba(255, 255, 255, 0.55);       /* píldoras */
--cg-bg-hoja: rgba(255, 255, 255, 0.74);  /* paneles grandes con texto */
--cg-fill: rgba(31, 42, 61, 0.07);        /* rellenos dentro del cristal */
--cg-blur: blur(24px) saturate(170%);
--cg-shadow:
  inset 0 1px 8px rgba(255, 255, 255, 0.55), inset 0 -5px 12px rgba(43, 70, 168, 0.06),
  0 8px 24px rgba(25, 45, 95, 0.14), 0 1px 3px rgba(25, 45, 95, 0.08);
--cg-rim: linear-gradient(
  135deg,
  rgba(255, 255, 255, 1),
  rgba(255, 255, 255, 0.35) 22%,
  rgba(120, 140, 190, 0.14) 50%,
  rgba(255, 255, 255, 0.3) 78%,
  rgba(255, 255, 255, 0.95)
);
```

### Oscuro (`:root[data-theme='dark']`)

```css
--cg-bg: rgba(28, 42, 82, 0.6);
--cg-bg-hoja: rgba(17, 26, 46, 0.74);
--cg-fill: rgba(205, 220, 255, 0.09);
--cg-shadow:
  inset 0 1px 8px rgba(205, 220, 255, 0.08), inset 0 -5px 12px rgba(0, 0, 0, 0.18),
  0 8px 24px rgba(0, 0, 0, 0.4);
--cg-rim: linear-gradient(
  135deg,
  rgba(222, 232, 255, 0.55),
  rgba(222, 232, 255, 0.14) 22%,
  rgba(222, 232, 255, 0.04) 50%,
  rgba(222, 232, 255, 0.1) 78%,
  rgba(222, 232, 255, 0.36)
);
```

En oscuro el canto es mucho más tenue: un borde blanco fuerte sobre fondo oscuro se lee como un aro.

## CSS del material

```css
.cristal {
  position: relative;            /* el canto se posiciona contra la pieza */
  background: var(--cg-bg);
  border: 1px solid transparent; /* sin borde parejo */
  -webkit-backdrop-filter: var(--cg-blur);
  backdrop-filter: var(--cg-blur);
  box-shadow: var(--cg-shadow);
}

/* Canto especular: degradé recortado a un anillo con máscara. */
.cristal::before {
  content: '';
  position: absolute;
  inset: -1px;
  padding: 1.2px;                /* grosor del anillo */
  border-radius: inherit;
  background: var(--cg-rim);
  pointer-events: none;
  -webkit-mask:
    linear-gradient(#000 0 0) content-box,
    linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask:
    linear-gradient(#000 0 0) content-box exclude,
    linear-gradient(#000 0 0);
}

/* Rellenos dentro de un panel de cristal: translúcidos, nunca otro cristal. */
.cristal .relleno { background: var(--cg-fill); }
```

La máscara pinta el degradé sólo donde la capa `content-box` y la capa completa **no** se superponen (`xor` / `exclude`): queda el anillo del `padding`.

## Cómo se aplica a un elemento

1. Definir los tokens en un contenedor (o en el propio elemento) y los de oscuro bajo `:root[data-theme='dark']`.
2. Dar al elemento la receta (`.cristal` o el selector que corresponda) con su `border-radius`; el canto lo hereda.
3. Para activarlo y revertirlo con una sola línea, colgar todo de un atributo (`data-cristal`) en el contenedor: quitarlo devuelve las superficies opacas.
4. Dentro del panel, el texto usa los tokens de tinta normales y los rellenos usan `--cg-fill`. Un elemento seleccionado conserva su color sólido (no se vuelve translúcido).
5. Si la pieza es un panel con texto largo, usar `--cg-bg-hoja`.

## Fallbacks (obligatorios)

```css
/* Sin backdrop-filter: opaco, o el texto queda sobre el mapa crudo. */
@supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
  .cristal { background: <superficie opaca>; }
}

/* Transparencia reducida o contraste alto: opaco y sin desenfoque. */
@media (prefers-reduced-transparency: reduce), (prefers-contrast: more) {
  .cristal {
    background: <superficie opaca>;
    -webkit-backdrop-filter: none;
    backdrop-filter: none;
  }
  .cristal .relleno { background: <relleno opaco>; }
}

/* Contraste alto: vuelve un borde sólido, porque el canto desaparece. */
@media (prefers-contrast: more) {
  .cristal { border-color: <color de línea>; }
}
```

## Cuándo usarla

- **Sólo capas flotantes sobre contenido**: buscador, hoja inferior y controles sobre el mapa, barras que flotan sobre una lista que se desplaza.
- Que haya algo que difuminar: sobre un fondo liso es una superficie opaca más cara.
- **No** en tarjetas de contenido, formularios, ventanas ni menús: ahí manda la legibilidad y el opaco.
- Nunca cristal sobre cristal.

## Legibilidad

Verificada en la prueba del mapa (claro y oscuro): con `--cg-bg-hoja` en 0,74 el texto tinta y el gris secundario conservan más de 7:1 incluso sobre las zonas más cargadas del mapa. Con 0,4 de tinte las etiquetas del mapa se transparentaban bajo el texto. Si se baja el tinte, volver a medir.

## Límites

- **No hay refracción**: el efecto de iOS deforma lo que pasa por debajo con un filtro SVG (`feDisplacementMap`). `backdrop-filter` con `url(#filtro)` sólo anda en Chromium y no en Safari/iOS ni Firefox, así que la receta es sólo desenfoque + canto + sombras.
- **Costo**: `backdrop-filter` obliga al navegador a renderizar lo de atrás en una capa aparte en cada cuadro. En un teléfono modesto, con un mapa que se mueve, cada pieza con cristal suma. Limitarlo a pocas piezas y no animar su tamaño con el desenfoque activo más de lo necesario.
- La saturación y el desenfoque cambian el color percibido del mapa detrás; no usar donde el color del fondo codifica información.

## Dónde se usa

Prueba en curso: sólo el buscador (`.m-searchbar`) y la hoja de la flota (`.m-sheet`) de la pantalla del mapa móvil, bajo `data-cristal` en `MobileMapPage`. El resto del móvil sigue opaco, salvo el riel segmentado (abajo). La decisión final de adoptarlo, ampliarlo o retirarlo es del usuario. Código: bloque «Prueba de cristal en el mapa» al final de `frontend/src/styles/mobile.css` y su par oscuro al final de `frontend/src/styles/dark.css`.

### Excepción: riel segmentado (`Segmentos`)

Prueba acotada en el riel `.m-chips` de Camiones y Reportes, colgada de `data-cristal` en `Segmentos.tsx` (quitarlo la revierte). La opción elegida (`aria-pressed="true"`) es una píldora con la receta: `--cg-bg`, `--cg-blur`, canto en `::before`, sombra propia `--rc-sombra` (más chica, para que el scroll del riel no la recorte). El riel pasa a una pista neutra tintada (`--rc-pista`, `#e3e8f2` en claro y `#0a1124` en oscuro) y el padding se mueve a la pista. Texto elegido en `--m-ink`, el resto en `--m-muted`; sin cambio de peso para que el ancho no varíe. Los tokens `--cg-*` se comparten con el mapa (selector agregado en `mobile.css` y `dark.css`); en oscuro `--cg-bg` sube a `rgba(88, 112, 200, 0.42)` para despegarse de la pista. Fallbacks: sin `backdrop-filter` y con transparencia reducida o contraste alto la píldora es opaca (`--m-plano`), y con contraste alto lleva borde sólido. Código: bloque «Excepción de cristal en el riel segmentado» al final de `mobile.css` y de `dark.css`.
