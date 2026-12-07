# DESIGN — Auditext

Independiente del framework. Fuente de verdad de los tokens: CSS custom properties (`:root`) en `design/entrevista_modelo.html`; equivalentes Python (CustomTkinter) en `design/tokens.py`. Modelo aprobable: `design/entrevista_modelo.html` (capturas en `design/capturas/`). `design/capturar.py` regenera las capturas con Chrome headless.

## 1. Dirección

Herramienta de trabajo, no producto de marketing. Tranquila, densa donde hace falta, con una sola cosa que destaca por pantalla: lo que el usuario tiene que leer ahora (en Entrevista, la respuesta sugerida).

- Neutros casi negros con tinte frío leve, un único acento verde azulado apagado. Nada de violeta ni degradados.
- Estructura por líneas de 1 px y diferencia de fondo, no por tarjetas con sombra. Sin cajas dentro de cajas.
- Íconos de trazo propios (SVG de 1.6 px; en CTk, Segoe MDL2 Assets). Cero emojis.
- Movimiento mínimo: color 150 ms, `scale(.97)` al presionar, latido del punto de grabación y cursor de streaming. Todo se apaga con `prefers-reduced-motion`. Nada de blur ni sombras.
- Liviano: sin imágenes ni fuentes empaquetadas; Segoe UI Variable Text → Segoe UI → system-ui.

## 2. Tokens

| Token | Oscuro | Claro | Uso |
|---|---|---|---|
| `--bg` | `#121316` | `#F5F5F2` | fondo de contenido |
| `--sidebar` | `#0E0F11` | `#ECECE8` | navegación |
| `--surface` | `#1A1B1F` | `#FFFFFF` | botones, inputs, hover |
| `--sunken` | `#0F1012` | `#EFEFEB` | paneles secundarios (transcripción) |
| `--line` | `#2B2D33` | `#D9D9D3` | divisores, bordes (decorativos) |
| `--text` | `#ECEDEF` | `#18191C` | texto principal |
| `--muted` | `#A3A6AD` | `#51545B` | texto secundario |
| `--faint` | `#8A8D95` | `#62656C` | metadatos, horas |
| `--accent` | `#3DB58C` | `#17775A` | acción primaria, activo, "Vos" |
| `--accent-hover` | `#52C79D` | `#10624A` | hover del primario |
| `--on-accent` | `#07140F` | `#FFFFFF` | texto sobre acento |
| `--sel` | `#1E2A26` | `#DCEDE6` | ítem de nav activo |
| `--danger` | `#F2666F` | `#B42332` | grabando, terminar, error |
| `--warn` | `#E4A94B` | `#8A5A00` | procesando, aviso |

Contraste WCAG medido con `tokens.contraste()` (mínimo 4.5:1 en texto): oscuro — text/bg 15.9, muted/bg 7.6, faint/bg 5.6, accent/bg 7.2, on-accent/accent 7.3, danger/bg 6.1, warn/bg 8.9; claro — text/bg 16.1, muted/bg 6.9, faint/bg 5.3. Los pares de `design/tokens.py` se verifican con `python design/tokens.py`.

Reglas: el acento nunca se usa como fondo de superficies grandes; el rojo solo significa grabando/destructivo/error; el color nunca es el único indicador (siempre acompaña texto o forma).

**Tipografía** (px; en CTk, tamaños de `TIPO`): display 22/650 · título 17/650 · respuesta 19/400 (interlínea 1.6, ancho máx. 60 ch) · cuerpo 14/400 (1.5) · etiqueta 12/600 mayúsculas, tracking .04em · chico 12. Números de tiempo con `tabular-nums`.

**Espaciado** (escala de 4): 4 · 8 · 12 · 16 · 24 · 32. Padding de pantalla 24/32 (16 en ventana chica). **Radios**: controles 6 px; paneles y divisores 0; punto de estado círculo.

## 3. Componentes

- **Botón primario**: fondo `accent`, texto `on-accent`, 36 px alto, 600. Uno por pantalla como máximo (en Entrevista no hace falta: la acción es escuchar). Hover `accent-hover`, `:active` scale .97.
- **Secundario**: fondo `surface`, borde `line`, texto `text`. Hover: borde `faint`.
- **Terciario/texto**: sin borde, texto `muted`, hover `surface`. Para acciones de baja jerarquía.
- **Peligro**: secundario con texto y borde `danger`; hover con 12 % de `danger`. Siempre con verbo claro ("Terminar sesión") y confirmación antes de perder datos.
- **Input**: `surface`, borde `line`, 36 px, foco con anillo 2 px `accent`; error: borde `danger` + mensaje debajo en `danger`.
- **Lista / transcripción**: filas sin borde, hora (`faint`) + hablante (`muted`, 600; "Vos" en `accent`) + texto. Fragmento en curso en `muted` con cursor.
- **Panel**: separación por `line` y cambio de fondo (`sunken`), sin sombra ni borde redondeado.
- **Navegación**: columna de 208 px (`sidebar`), ítems 36 px; activo = fondo `sel` + ícono `accent` + 600. Con ancho < 1100 px pasa a riel de 60 px solo íconos (con tooltip/título accesible).
- **Estados**: *Grabando/escuchando* — punto `danger` con latido + "Escuchando · 12:48 min" (duración de sesión). *Procesando* — punto `warn` fijo + texto de qué hace ("Transcribiendo…", sin porcentaje inventado). *Error* — texto `danger` con causa y acción ("No se encontró el micrófono. Elegí otro en Ajustes."). *Vacío* — una frase y la acción siguiente, sin ilustraciones.

## 4. Pantallas

- **Entrevista** (modelo hecho): cabecera con título, estado, Pausar / Terminar sesión. Cuerpo en dos columnas: izquierda 1.6fr con pregunta detectada (17 px) y debajo, tras una línea, la respuesta sugerida en 19 px con la idea clave en negrita y cursor mientras llega; barra inferior con Copiar (deshabilitado hasta que termine el streaming), Leer en voz alta, Otra versión. Derecha 1fr sobre `sunken`: transcripción de ambos lados con pie de fuente de audio + nivel. Scroll interno en respuesta y transcripción; las barras nunca desplazan la cabecera.
- **Archivos** (grabar/transcribir): cabecera + zona de selección de archivo como input amplio; abajo cola de trabajos en lista con estado a la derecha.
- **En vivo**: igual estructura que Entrevista sin columna de coach; transcripción a ancho completo.
- **Resolver**: input arriba, resultado abajo con la misma jerarquía de respuesta (19 px).
- **Historial**: lista a la izquierda (fecha, título, duración), detalle a la derecha sobre `sunken`; búsqueda arriba.
- **Ajustes**: columna única de 640 px, secciones separadas por línea, etiqueta arriba de cada control, claves enmascaradas.

## 5. Copy

Español rioplatense, voseo, verbos concretos ("Elegí", "Terminar sesión"), sin signos de exclamación ni "¡Genial!". Los errores dicen qué pasó y qué hacer. No inventar cifras. Etiquetas de sección en mayúsculas solo en rótulos de ≤3 palabras.

## 6. Implementación

- Web (pywebview/WebView2): copiar el bloque `:root` del modelo; tema claro por `data-theme="claro"`. Sin librerías; CSS < 6 KB.
- CustomTkinter: `design/tokens.py` (`OSCURO`, `CLARO`, `TIPO`, `ESPACIO`, `RADIO`). Radio 6 en botones (`corner_radius=6`), paneles `corner_radius=0`, `border_width=1` solo donde hay línea.
- Verificado en 1366×768 y 1024×640, oscuro y claro, sin desbordes.
