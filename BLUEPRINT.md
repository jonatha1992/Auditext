# Project Blueprint

## Estado actual

> Mapa rápido del código y guía de diagnóstico: [docs/MAPA-CODIGO.md](docs/MAPA-CODIGO.md).

`E:/Auditext` contiene ambas apps: `python/` para Python y `rust/` para Resolver y el motor experimental Vosk. Los datos compartidos siguen en la raíz: `auditext.db`, `.env`, `.cache/`, modelos, `data/`, además de `.venv`, FFmpeg y salidas. `python/core/paths.py` separa rutas de código, datos y recursos empaquetados; `rust/src/paths.rs` resuelve los datos en este orden: `AUDITEXT_HOME`, carpeta del ejecutable y carpetas superiores. VS Code se abre en la raíz; F5 ofrece **Iniciar Auditext** (Python) y **Resolver Rust**. La carpeta vieja del crate ya no existe: el código Rust vive en `rust/`, pero el crate y el ejecutable se siguen llamando `resolver-rs`.

### Estado actual de Rust

- Resolver: **Detener → Iniciar** funciona (`rust/src/ui/session_control.rs`); el botón **Guardar** guarda la sesión en la tabla `transcripciones` y en `.txt` (`rust/src/history.rs`); la barra lateral se colapsa por debajo de 860 pt (`rust/src/ui/nav.rs`). Flag de prueba: `--test-stop-restart`.
- Auditoría de paridad contra Python en `logs/AUDITORIA-RUST.md`: 51 hallazgos. Cinco graves arreglados: Historial ya no borra el audio, En vivo vacía los eventos antes de detener, Entrevista tiene Reintentar/Descartar, Importar NotebookLM se destraba solo y Probar micrófono corta a los 90 s. Quedan 46 pendientes. `cargo test`: 123 tests; clippy 0.
- Pendiente de interfaz: microinteracciones (spinner de carga, avisos tipo toast, animaciones cortas). Python tiene toasts y Rust no. El diseño lo hace Claude antes de implementarlo.
- Fase 8 (retirar Python): una pantalla se retira solo cuando Jonatan la probó en Rust.

Aplicación de escritorio offline-first para transcripción de audio con faster-whisper. En `dev` está mergeado PR #10 (AUD-1..AUD-5: historial Q&A, perfiles NotebookLM, tolerancia a caída del coach, corrección del flujo Live y fuentes de audio). Se recreó `.venv` con CPython 3.11.17 y se instalaron las dependencias. Suite: 514 passed y 226 subtests passed; cinco warnings no bloqueantes. El único primer intento falló porque requirements.txt no incluye pytest; se instaló en el venv para ejecutar la suite.

- Ejecutable local `dist/windows/AudioText/AudioText.exe` (26,34 MiB; carpeta total 1193,47 MiB, `_internal` 1150,08 MiB) compilado con PyInstaller (`AudioText.spec`) incluyendo `auditext-audio-v2.exe`, las 4 DLLs de Vosk en `_internal/vosk/bin/` y `vosk-model-small-es-0.42` en `_internal/models/vosk/vosk-model-small-es-0.42/`. Sin `.env` ni claves en `dist/`. Bases locales de Resolver copiadas en `dist/windows/AudioText/.cache/resolver-fts/default/`. Arranque real: ventana `AudioText` visible en 7,61 s, RSS 116,36 MiB (116,46 MiB estabilizado), cierre limpio (rc=0) y `logs/errores.log` vacío. Binario empaquetado `auditext-audio-v2.exe --stream` contra modelo empaquetado con `PATH` aislado a `_internal/vosk/bin` emitió `ready` (`load_ms=475.8`) con rc=0. Suite: 634 passed, 7 skipped, 257 subtests passed (con `AUDITEXT_RESOLVER_INDEX_DIR` temporal vacío); 21 passed en focalizados (`test_rust_voice_engine.py`, `test_resolver_material.py`). Gate `--changed`: 0.
- #40687: DeepSeek envía `deepseek-flash` con `thinking.type=disabled`. Se conserva el override `DEEPSEEK_MODEL`, la rotación de claves y los proveedores de respaldo.
- #40688: Resolver reconoce consignas nominales, pedidos indirectos y temas con formato explícito sin llamar a un modelo para detectarlos. Mantiene español oral profesional: núcleo breve, claves solo si aportan y, cuando se pide, una sola frase sin ampliación.

- #41050: Resolver, Examen oral, Práctica oral y Entrevista/Simulacro comparten un tono rioplatense natural en español, también en pistas, reintentos y respaldos. Conservan términos técnicos y los explican cuando hace falta. No cambia el inglés ni se agregan llamadas externas; armado de prompt de Resolver: 216,83 → 216,73 µs. Verificación: 667 pruebas, 257 subpruebas y gate 0. Pendiente prueba de tono con proveedores reales; el `.exe` no se recompiló.

- #41045: el detector compartido reconoce preguntas sin signos que arrancan con «ah, vale…». El replay de Resolver pasó de cero a una llamada completa al asistente simulado por turno. La consigna explícita al final del ejemplo del taxi conserva el contexto previo. En Tk con Vosk y DeepSeek real, la primera respuesta visible llegó en 3,27–3,45 s y la explicación completa en 3,49–3,56 s. Verificación independiente: 711 pruebas pasadas, 1 omitida, 266 subpruebas y gate 0. F1 ya se detectaba con Vosk y Gemini; esas cifras de latencia corresponden al ejemplo del taxi. Sin recompilar el `.exe`.

### Detección de hiperparámetro en Resolver (#41095)

El STT «e es un hiper parámetro dame dos ejemplos» perdía el interrogativo y no llegaba a la detección. `spoken_metrics.py` recupera la pregunta solo si coincide la consigna completa; deja intactos fragmentos y afirmaciones ambiguos. La unión de fragmentos que ya hace `InterviewLiveSession` conserva «dame dos ejemplos»: una detección y un envío al coach por turno, tanto de corrido como en dos cierres. Sin cambios en interfaz ni en el cierre del turno.

| Detector de texto (8 entradas, 9 tandas de 24 000 llamadas por fase) | Antes | Después |
| --- | ---: | ---: |
| Mediana (µs/llamada) | 68,741 | 63,740 |
| Pico de asignaciones Python con `tracemalloc` (B) | 3230 | 3068 |
| Eventos de archivos, sockets o SQLite durante la detección | 0 | 0 |

Medición descriptiva del detector, no del arranque ni del tiempo de respuesta. Verificación offline: 5 subpruebas fallaron antes por la regresión; después, 139 pruebas y 130 subpruebas pasaron con el coach simulado en el replay. Evidencia y comandos en `C:/Users/PC-ASUS/AppData/Local/hermes/cache/scratch/auditext-41095/` (`pytest_offline.py`, `rojo.log`, `verde.log`, `bench.py`, `linea_base.json`, `despues.json`). Sin audio, ventanas, llamadas externas ni recompilación; ticket abierto.

### Preguntas tras un preámbulo en Examen oral (#41095)

El 16/12/2026 a las 12:38:10 se descartó «dane arrancamos en una frase que es el descenso del gradiente sin tecnicismos como para el oral». El detector no reconocía «que es» tras el preámbulo. El normalizador `spoken_metrics.py` reconoce aperturas conversacionales y pautas de formato seguidas de una pregunta o consigna explícita; no busca «que es» indiscriminadamente en afirmaciones. Conserva «en una frase» y «sin tecnicismos». `interview_live.py` mantiene el cierre existente y clasifica también «qué son» como definición. El replay textual pasó de cero a una detección y un envío al coach por turno, aislado y después de las dos afirmaciones reales (sin envío en ambas).

| Detector de texto: 12 entradas, 7 tandas de 18 000 llamadas por fase | Antes | Después |
| --- | ---: | ---: |
| Mediana (µs/llamada) | 106,193 | 87,587 |
| Pico de asignaciones Python (`tracemalloc`, B) | 4166 | 4277 |
| Eventos de archivos, sockets o SQLite | 0 | 0 |

Medición descriptiva del detector, no de apertura ni de latencia de voz. Verificación: 122 pruebas focalizadas y 143 subpruebas; suite offline con índice vacío: 715 pruebas, 9 omitidas y 290 subpruebas; gate `--changed` y `git diff --check` con salida 0. Scripts `bench_embedded.py` y `pytest_embedded_offline.py` en `scratch/auditext-41095/`. Sin dispositivos de audio, ventanas visibles, red ni recompilación; ticket abierto.

Diagnóstico aparte, sin cambios: el tramo registrado de la sesión contiene 90 avisos de cola llena del candidato entre las 12:31:25 y las 12:39:04. Los 30 niveles bajos tienen mediana 0,0004985 y no se encolan por quedar debajo de 0,001. Whisper puede consumir CPU con otros bloques y la cola llena descarta audio antiguo del candidato; no alimenta el detector del entrevistador (Rust+Vosk en esa sesión). No se midió la contención de CPU; el replay reproduce el descarte sin ese hilo.

### Admisión permisiva del coach en vivo (#41095)

El 16/12/2026 a las 13:34:05 Examen oral descartó la pregunta sobre entornos determinista y estocástico: «que es» quedaba detrás de un preámbulo que el extractor no reconocía. En Resolver, Examen y Prueba oral se conserva la interpretación existente y la unión de fragmentos identificables. Si el extractor no encuentra una consigna, `spoken_metrics.py` busca señales en cualquier posición del turno actual, con un mínimo de cuatro palabras en el turno. Conserva el último pedido independiente, sus continuaciones coordinadas y formato; no inventa términos que el STT haya deformado. «Querés» solo marca coordinación y no activa la admisión. No cambian el cierre, los temporizadores ni el despacho en `interview_live.py`; hay una detección y un envío al coach simulado en el replay del caso real.

| Replay textual de 48 registros del 16/12/2026 | Antes | Después |
| --- | ---: | ---: |
| Recall con el turno F1 completo corroborado por el fixture existente | 4/12 (33,3 %) | 12/12 (100 %) |
| Recall usando solo las cadenas crudas visibles en el log | 3/12 (25,0 %) | 11/12 (91,7 %) |
| Falsos positivos | 0/36 | 0/36 |
| Mediana (µs/llamada, 7 tandas de 14 400) | 121,71 | 145,20 |
| Pico de asignaciones Python (`tracemalloc`, B) | 5694 | 5685 |
| Eventos de archivos, sockets o SQLite durante la detección | 0 | 0 |

Una pregunta de F1 estaba fuera de los 120 caracteres registrados: se repitió el turno conocido solo después de comprobar prefijo y longitud contra el log. Los demás textos se reprodujeron tal como quedaron registrados, incluso si estaban truncados. Las etiquetas manuales, resultados por fila y comandos de reproducción quedan en `C:/Users/PC-ASUS/AppData/Local/hermes/cache/scratch/auditext-41095/` (`corpus_real.py`, `corpus_antes.tsv`, `corpus_despues.tsv`). Estas cifras miden admisión textual, no apertura ni exactitud de las respuestas. Suite offline con índice vacío: 721 pruebas pasadas, 10 omitidas y 357 subpruebas; gate `--changed` y `git diff --check`: salida 0. Sin audio real, red, ventanas visibles ni recompilación; ticket abierto.

### Voz oral de estudiante argentino en Resolver y Examen oral (#41123)

Las respuestas de Examen oral y Resolver sonaban a manual técnico (punto y coma, sustantivos abstractos, definiciones de libro). Se actualizaron `python/infrastructure/services/oral_style.py` (`SPANISH_ORAL_STYLE`, `SPANISH_ORAL_FEWSHOT`, `SPANISH_ORAL_STUDENT_STYLE`) y las reglas de registro/salida en `python/infrastructure/services/interview_live.py` (`_PLAIN_LANGUAGE_RULES`, `_ORAL_STYLE_BY_LANGUAGE`, `_RESOLVER_RESPONSE_RULES`, `_EXAM_RESPONSE_RULES`, sin sumar líneas al archivo) traduciendo `humanizador-latam`: voseo y primera persona, frases cortas de una idea sin punto y coma ni incisos largos, palabras cotidianas antes del término técnico, máximo un conector oral real, prohibición de frases de manual/IA y slang forzado, y un ejemplo corto Mal/Bien solo en el coach (no en el simulador). No se tocó detección de preguntas ni `question_classifier`.

| Medición (`scratch/auditext-41123/bench_oral_style.py`, 10 preguntas reales en DeepSeek/Groq) | Antes | Después |
| --- | ---: | ---: |
| Largo de prompt `examen_oral:es` (chars / ~tokens) | 5641 / 1410 | 6577 / 1644 |
| Largo de prompt `resolver:es` (chars / ~tokens) | 5251 / 1313 | 6135 / 1534 |
| Armado de prompt `resolver:es` (mediana µs) | 33,98 | 34,00 |
| Latencia mediana de respuesta (s) | 1,71 | 1,73 |
| Punto y coma (`;`) en R / en A | 2 / 4 | 0 / 0 |
| Tuteo / España / slang forzado / frases prohibidas en R | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| Voseo / conectores orales reales en R | 0 / 0 | 3 / 4 |
| Largo medio de R (palabras) | 42,3 | 43,7 |

Suite completa con índice vacío: `757 passed, 9 skipped, 357 subtests passed`; `gate.py --changed` y `git diff --check` con salida 0. Evidencia completa en `C:/Users/PC-ASUS/AppData/Local/hermes/cache/scratch/auditext-41123/` (`bench_oral_style.py`, `before.json`, `after.json`, `compare.py`). Sin ventanas, audio ni recompilación; ticket `#41123` abierto.

## Piloto local de recuperación académica (#40959)

Verificación: 59/59 fuentes, 2131 pasajes y 2131 vectores. En siete preguntas evaluables, guía/FTS/híbrido cubrieron 1/3/4 de 11 criterios y completaron 0/2/2 preguntas. Medianas: 0,27/0,30/12,43 ms; sincronización de la guía: 80,1 s. Pico RSS de FTS: 25,5 MiB; híbrido: 520,3 MiB. No activar vectores por defecto: no mejoraron el número de preguntas cubiertas por completo. 33 pruebas focalizadas y gate 0.

No está integrado en Resolver. Solo usa el cuaderno Inteligencia Artificial y el perfil `default`, fijados en código; no cambia el perfil global. La ingesta consulta el catálogo, procesa una fuente por vez, confirma cada fuente en SQLite y retoma por metadatos. `--refresh` comprueba cambios de texto que no aparezcan en el catálogo; conserva los últimos pasajes en caso de error de lectura. SQLite, guía, etiquetas de evidencia y modelo quedan en `.cache/ia-pilot/` (ignorado por Git). No se imprimen pasajes ni se envían a un servicio de embeddings.

Reproducción desde la raíz (Bash, Windows; entorno probado: Python 3.11, SQLite 3.42, `notebooklm-mcp-cli` 0.18.0, `onnxruntime` 1.32.0, `tokenizers` 0.23.3, `numpy` 2.4.6 y `psutil` 7.2.2):

```bash
export PYTHONUTF8=1 OPENBLAS_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
p=.venv/Scripts/python.exe
$p -m tools.ia_pilot_ingest          # repetir para verificar que reutiliza las fuentes
$p -m tools.ia_pilot_search guide    # llama a sync_study_context; única síntesis remota, en el mismo cuaderno
mkdir -p .cache/ia-pilot/model
model=https://huggingface.co/intfloat/multilingual-e5-small/resolve/614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx
for f in model_qint8_avx512_vnni.onnx tokenizer.json; do
  curl -fLsS --retry 2 "$model/$f" -o ".cache/ia-pilot/model/$f.part" &&
    mv ".cache/ia-pilot/model/$f.part" ".cache/ia-pilot/model/$f" || break
done
sha256sum .cache/ia-pilot/model/{model_qint8_avx512_vnni.onnx,tokenizer.json}
$p -m tools.ia_pilot_search index
for engine in guide fts hybrid; do $p -m tools.ia_pilot_search bench "$engine"; done
$p -m tools.ia_pilot_search search hybrid '¿Qué estructura de datos usa cada uno: BFS y DFS?'
$p -m pytest -q python/tests/test_ia_pilot.py python/tests/test_notebooklm_service.py python/tests/test_temario_index.py
python C:/Users/PC-ASUS/.agents/quality-gate/gate.py --changed
```

SHA-256 esperados: modelo `dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88`, tokenizer `0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39`.

El piloto compara la guía sincronizada y recortada con el selector vigente, FTS5/BM25 y fusión por rango de FTS5 con coseno de E5. Los tres comparten un presupuesto de 1800 caracteres. El índice usa pasajes de hasta 900 caracteres con solapamiento nominal de 160, inferencia ONNX en CPU con dos hilos y tandas de ocho, y escaneo exacto de vectores por bloques de 256. El benchmark guarda en `evidence.json` las referencias locales `(fuente, pasaje)` que respaldan cada faceta, excluye preguntas sin todas las facetas respaldadas y puntúa cuántas aparecen en el contexto entregado. La p50 incluye recuperación y recorte, tras una vuelta de calentamiento por pregunta; la sincronización y la carga fría del modelo van aparte. Es un piloto pequeño con evaluación por patrones, no una medición de corrección de respuestas generadas ni una prueba independiente por tema. La búsqueda se ejecuta con sockets y lanzamiento de procesos bloqueados por auditoría de Python; no cambia la red de Windows.

## Mejora léxica del piloto (#40961)

Sobre el índice `.cache/ia-pilot` existente (59 fuentes, 2131 pasajes, sin reingesta, sin vectores nuevos ni cambios en Resolver, presupuesto 1800 caracteres) se agregó `python/tools/ia_pilot_lexical.py` con técnicas léxicas generales: detección de contrastes con negador (`X Y` vs `no Y`), conjunción `AND` de términos raros por frecuencia documental, diversificación por fuente, recorte centrado en coincidencias sin tildes y fallback morfológico por prefijo.

Resultados medidos (solo cobertura de pasajes/facetas; no evalúa calidad de respuesta final):
- Conjunto original (7 preguntas evaluables, 11 facetas; `refuerzo` excluida):
  - `fts-baseline`: 2/7 completas, 3/11 facetas, p50 0,418 ms, primera 2,225 ms, pico RSS 24,39 MiB.
  - `fts` mejorado: 4/7 completas, 7/11 facetas (`bfs_dfs` y `supervisado` completos), p50 0,934 ms, primera 2,612 ms, pico RSS 24,39 MiB.
- Conjunto separado (`--holdout`, 3 preguntas nuevas con evidencia real: `descenso`, `retropropagacion`, `neurona`; 4 facetas):
  - `fts-baseline`: 2/3 completas, 3/4 facetas, p50 0,227 ms, primera 1,491 ms, pico RSS 23,63 MiB.
  - `fts` mejorado: 2/3 completas, 3/4 facetas, p50 0,889 ms, primera 1,576 ms, pico RSS 23,84 MiB.

```bash
for engine in fts-baseline fts; do .venv/Scripts/python.exe -B -m tools.ia_pilot_search bench "$engine"; done
for engine in fts-baseline fts; do .venv/Scripts/python.exe -B -m tools.ia_pilot_search bench "$engine" --holdout; done
```

## Resolver: selección de cuaderno y recuperación local

- Cada sincronización tiene un token ligado a la selección de perfil y UUID. Al cambiar de cuenta o cuaderno, se invalida el pedido pendiente; si vuelve tarde —aunque se haya vuelto al mismo cuaderno— no cambia la guía, el estado ni la selección persistida.
- Los índices locales existentes no se reindexaron: IA 59/59, Modelización 91/91, Proyectos 78/79. Pruebas con SQLite temporal verifican aislamiento por perfil y UUID y el respaldo con contexto existente si el índice falta, está corrupto o no devuelve pasajes; sin respaldo, el coach no consulta al proveedor.
- Benchmark real y en solo lectura, Proyectos: `PYTHONUTF8=1 .venv/Scripts/python.exe -m tools.resolver_bench 02e4c21b-b324-4b5d-8f33-04fc9f6a74a2 fts`. Resultado 1/2 antes y después: EDT recuperada (pasajes 81 y 146); ruta crítica no recuperada pese a tener evidencia (por ejemplo, pasaje 334). Queda pendiente; no se ajustó el ranking. No se midió el arranque de la GUI ni se recompiló el ejecutable.

### Importación incremental local (#40980)

`infrastructure.services.resolver_import.import_notebook(profile, notebook_id, title, catalog_profile=..., catalog=..., refresh=False)` recibe la selección explícita y el catálogo de ese mismo perfil ya obtenido por el llamador. Es síncrono: la UI debe invocarlo fuera del hilo visual, ignorar resultados tardíos si cambió la selección y recargar `resolver_material.local_subjects(profile)` solo al finalizar. `ValueError` indica selección inválida, `SourceError` falla del catálogo remoto y `sqlite3.Error` falla de persistencia. El retorno incluye `fetched`, `reused`, `failed`, `retained`, `available`, `chunks` y errores agrupados sin contenido.

Comparte esquema, partición, reintentos y transacciones por fuente con el piloto y el CLI. Mantiene pasajes previos si falla el contenido o si una fuente falta en una lista posterior; `--refresh` en CLI / `refresh=True` en el servicio fuerza lectura aun si los metadatos coinciden. El catálogo SQLite liviano por perfil publica un UUID solo cuando tiene pasajes confirmados y no abre índices de texto al listar; los tres índices legados de `default` siguen apareciendo por presencia del archivo. Si falla la publicación del catálogo, reintentar: los pasajes confirmados permanecen. No mover ni borrar manualmente índices sin su catálogo.

Medición del catálogo (mediana de nueve procesos Python por versión, tres índices legados y 30 índices sintéticos; después, uno registrado): 0,364 → 1,465 ms; RSS 21,680 → 22,648 MiB (delta de la llamada: 0 → 720 KiB); 3 → 3 comprobaciones de archivos de índices, 0 → 2 del catálogo, 0 → 1 SELECT de metadatos, 0 → 0 índices abiertos o filas de contenido leídas, 3 → 4 materias. No mide el arranque de la GUI. Muestras y script: `C:/Users/PC-ASUS/AppData/Local/hermes/cache/scratch/auditext-40980/`.

La prueba de servicio registró 621 pasadas y 247 subpruebas (4 advertencias). La UI ya está integrada: `interview_material_ui.py` muestra el catálogo local y abre el diálogo bajo demanda; `resolver_import_dialog.py` gestiona selección y progreso en Tk, delega trabajo a un hilo y vuelve al hilo visual para mostrar el resultado. El servicio y el catálogo conservan la ingesta y persistencia; la prueba reemplaza solo al cliente externo y usa SQLite temporal. No se rediseñó ni se tocaron tokens.

QA Tk del 15/12/2026: primera importación (2 pasajes), reimportación sin descargar contenido, error HTTP 403 sin pérdida de pasajes y resultado tardío de otra cuenta sin restaurar la selección que el usuario limpió. Abrir Resolver no hizo conexiones ni llamadas al cliente. Se eliminó el encabezado duplicado del diálogo (ya lo muestra `FormDialog`). Regresión: `python/tests/test_resolver_import.py -k tk_import`. Pruebas focalizadas: 82 pasadas. Suite verificada sin tubería: 622 pasadas, 247 subpruebas y 4 advertencias; la corrida previa tuvo 615 pasadas y 7 omitidas, sin registrar el motivo. Gate `--changed`: 0.

| Apertura de Resolver (mediana, 3 procesos por fase) | Antes del ajuste | Después |
| --- | ---: | ---: |
| Construcción hasta `update_idletasks()` (ms) | 2083,55 | 2075,57 |
| RSS en ese punto (MiB) | 106,02 | 105,89 |
| SELECT / filas de catálogo / filas de contenido | 1 / 1 / 0 | 1 / 1 / 0 |
| Llamadas externas | 0 | 0 |

Comparación descriptiva: ese primer punto todavía no implica ventana mapeada. Medición posterior hasta ventana mapeada a 1366×768: 2339,52 ms y 107,28 MiB; sin línea base comparable para ese punto. El probe anterior dejó las materias en un índice sintético, pero inicializó el esquema de la base de configuración por defecto; el probe nuevo redirige ambas bases a SQLite temporal. Evidencia en `C:/Users/PC-ASUS/AppData/Local/hermes/cache/scratch/auditext-40980/` (`qa-focused.log`, `qa-suite.log`, `antes-qa.jsonl`, `despues-qa.jsonl`, `qa_capture.py`, `resolver-*.png`, `importacion-*.png`). Diálogo legible a 1366 y con la ventana padre a 1266 px (mínimo observado para los controles medidos; 390 px no cabe). Queda fuera de este ajuste el recorte del texto auxiliar de audio incluso a 1366 px y el nombre del micrófono a 1266 px.

## Latencia de Resolver con DeepSeek Flash (#40973)

Medición del 14/12/2026 (hora argentina), en `dev` (`126d098` más los cambios locales existentes): pregunta textual normalizada → `coach_assist(mode='resolver')` → primer fragmento SSE con texto no blanco, primer parcial con respuesta parseada y retorno final. No mide captura de audio, transcripción, interfaz ni calidad. Dos rondas sin historial, con orden invertido, una misma pregunta por materia en ambos modos. SQLite en solo lectura y guías ya cargadas desde `auditext.db`. Se usó el selector normal de Resolver: tope de 1800 caracteres, con 1798 en RAG y 810/1547 en las guías de IA/Modelización. No se igualó artificialmente el tamaño.

| Materia | Contexto | n Flash | Primer texto p50 (s) | Primer parcial p50 (s) | Final p50 (s) | Búsqueda/selección p50 (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| IA (BFS/DFS) | RAG | 2 | 1,926 | 2,006 | 2,519 | 6,838 |
| IA (BFS/DFS) | Guía | 2 | 1,529 | 1,589 | 2,143 | 0,715 |
| Modelización (bisección) | RAG | 2 | 1,587 | 1,711 | 2,404 | 9,724 |
| Modelización (bisección) | Guía | 2 | 1,434 | 1,518 | 2,710 | 0,771 |
| Proyectos (EDT) | RAG | 2 | 2,092 | 2,211 | 2,676 | 4,856 |
| Solo materias con par | RAG | 4 | 1,593 | 1,711 | 2,404 | 7,510 |
| Solo materias con par | Guía | 4 | 1,469 | 1,545 | 2,436 | 0,715 |

Diez turnos válidos: HTTP 200 de `api.deepseek.com`, SSE declaró `deepseek-flash` con cierre `stop`, y Resolver devolvió `DeepSeek`. Un turno de Proyectos empezó con Flash pero terminó en Groq (4,091 s); se excluyó completo y se tomó una muestra adicional. Proyectos no tenía guía cacheada: no hay comparación para esa materia. En esta muestra la guía dio primer texto antes en las dos materias comparables; el resultado final cambió de sentido según la materia. No alcanza para afirmar una ventaja general de generación.

**Sincronización de guía, histórica y fuera de las medianas:** `logs/error_log.txt` registra 48,695 s para IA (14/12/2026) y 50,712 s para Modelización (10/12/2026), en los ciclos con longitud coincidente con la caché. No se volvió a sincronizar ni se reindexó. Reproducción, muestras y verificador: `C:/Users/PC-ASUS/AppData/Local/hermes/cache/scratch/auditext-40973/` (`bench.py`, `runs.jsonl`, `supplement.jsonl`, `verify.py`, `summary.json`; sin claves ni texto del material ni respuestas). Gate 0. Las pruebas focalizadas dieron 112 pasadas y un fallo de catálogo al detectar los índices reales; con un directorio de índices vacío exclusivo del proceso de prueba, 113 pasadas y 17 subpruebas.

## Respuestas finales de Resolver: RAG frente a guía cacheada (#40987)

Comparación pareada de `coach_assist(mode='resolver')`, sin historial, alternando el orden y usando los selectores normales. Siete preguntas del piloto de IA y una de Modelización (bisección); Proyectos no entró por falta de guía. Los 16 turnos fueron HTTP 200, SSE `deepseek-flash` con `stop` y `[DONE]`, y resultado final de DeepSeek; sin respaldo de otro proveedor. Se leyeron los índices y las guías de `auditext.db` en solo lectura. El scratch de #40973 ya no estaba disponible; se reutilizaron los servicios y selectores registrados en ese ensayo, no sus muestras.

| Métrica (8 pares) | RAG local | Guía cacheada |
| --- | ---: | ---: |
| Criterios detectados en la respuesta final | 6/14 | 7/14 |
| Contradicciones de la rúbrica detectadas | 0 | 0 |
| Facetas detectadas en el contexto seleccionado | 8/12 | 1/12 |
| Preguntas con todas las facetas en el contexto | 5/8 | 0/8 |
| Selección p50 (ms) | 2,96 | 0,58 |
| Primer texto SSE p50 (ms) | 674,39 | 663,08 |
| Primer parcial parseado p50 (ms) | 765,10 | 740,13 |
| Retorno final p50 (ms) | 1367,69 | 1375,58 |

Balance RAG: **1 victoria, 5 empates y 2 derrotas** por rúbrica. RAG obtuvo el punto adicional de punto medio y conservación de la mitad con cambio de signo en bisección. La guía obtuvo un punto adicional sobre objetivos conocidos en la pregunta en inglés y otro sobre generalización en sobreajuste. Solo IA: 4/12 vs 6/12 criterios finales y 7/11 vs 1/11 facetas de contexto (RAG vs guía).

Se fijó la rúbrica antes de generar (+1 por coincidencia, 0 sin evidencia y −1 por contradicción específica); el evaluador automático recibió las respuestas finales con etiquetas A/B aleatorias, sin el tratamiento. Son indicadores léxicos, no revisión humana, y un cero no demuestra omisión ni ausencia de error. La cobertura de contexto es otra métrica y usa las facetas del bench de recuperación. Una sola generación por brazo, temas repetidos en IA y una sola pregunta de Modelización; no extrapolar. No se midió sincronización ni interfaz.

No usar esta muestra para reemplazar la guía o afirmar mejor calidad final por tener más cobertura. Mantener ambas opciones; antes de cambiar el predeterminado, repetir con revisión semántica ciega y más preguntas que distingan las fuentes. Evidencia de ejecución (solo métricas y diseño): `C:/Users/PC-ASUS/AppData/Local/hermes/cache/scratch/auditext-40987/`. Ticket abierto.

## Unificación de Resolver y Práctica oral (#40977)

Se eliminó la pestaña y la instancia duplicada `view_practica` (`PracticeFrame`) en `python/presentation/views/interfaz.py`, integrando `practica_oral` dentro de `RESOLVER_MODES` en `python/presentation/views/interview_config.py`. La pestaña única **Resolver** alterna dinámicamente entre `resolver`, `examen_oral` y `practica_oral` (encabezados/copy vía `mode_ui_copy`, tarjeta FTS local vs NotebookLM diferido extraída a `python/presentation/views/interview_material_ui.py`, controles de audio/micrófono y simulación académica). `practice_frame.py` queda sin uso en el shell principal por compatibilidad de tests.

Medición antes/después (mediana de 3 procesos Python aislados en Windows, `crear_interfaz(root)` + `update_idletasks()`):
- Antes (2 frames: `view_resolver` + `view_practica`): **2489,9 ms**, RSS **107,97 MiB** (delta sobre root: **+40,79 MiB**).
- Después (1 frame unificado `view_resolver`): **2081,5 ms** (**-408,4 ms / -16,4%**), RSS **104,77 MiB** (**-3,20 MiB**, delta sobre root: **+37,61 MiB / -7,8%**).

## Archivos clave

- `.vscode/settings.json`
- `CLAUDE.md`
- `docs/DECISIONS.md`
- `python/infrastructure/audio/process_loopback.py`
- `python/infrastructure/repositories/sqlite_repository.py`
- `python/infrastructure/services/groq_provider.py`
- `python/infrastructure/services/interview_live.py`
- `python/infrastructure/services/interview_simulation.py`
- `python/infrastructure/services/microphone_test.py`
- `python/infrastructure/services/notebooklm_service.py`
- `python/infrastructure/services/nvidia_provider.py`
- `python/infrastructure/services/provider_chain.py`
- `python/infrastructure/services/summarizer.py`
- `python/infrastructure/services/tts.py`
- `python/presentation/views/interview_frame.py`
- `python/presentation/views/loading.py`
- `python/presentation/views/microphone_test_frame.py`
- `python/tests/conftest.py`
- `python/tests/test_coach_outage.py`
- `python/tests/test_groq_provider.py`
- `python/tests/test_interview_live_session_resume.py`
- `python/tests/test_interview_simulation.py`
- `python/tests/test_loading_indicator.py`
- `python/tests/test_microphone_test_frame.py`
- `python/tests/test_microphone_test_service.py`
- `python/tests/test_notebook_profile_guards.py`
- `python/tests/test_notebooklm_service.py`
- `python/tests/test_process_loopback_sources.py`
- `python/tests/test_provider_chain.py`
- `python/tests/test_repository.py`
- `python/tests/test_simulation_flow.py`
- `python/tests/test_simulation_retry_buttons.py`
- `python/tests/test_summarizer.py`
- `python/tests/test_tts_stop.py`
## Cambios recientes

- 2026-11-23: unificación de auditext-lite. Vista «Diligencia» (`python/presentation/views/diligencia_frame.py`, controlador `python/presentation/controllers/diligencia.py`, dominio `python/core/domain/diligencia.py`, `python/infrastructure/diligencia/{parser,report_docx}.py`), sugerencias reglas+Ollama (`python/infrastructure/services/call_analysis.py`), `python/infrastructure/audio/{telephone_preprocess,segment_playback}.py`, licencia remota opcional (`python/infrastructure/services/license_control.py`, `python/presentation/license_gate.py`). Todo con carga perezosa. 16 tests de entrevista fallaban ya antes (test_interview_answer_lang, test_interview_intent_rule).

- b762a7b	2026-10-24	chore: add vscode settings and analysis docs
- 4e204fb	2026-10-07	fix(repository): propagar excepciones al guardar y restringir matching por sufijo a prefijo numerico de timestamp
- d2af4be	2026-09-23	Merge PR #10: AUD-1..AUD-5 Q&A history, NotebookLM profiles, coach outage, Live freeze, audio sources
- 3b44766	2026-09-23	AUD-5 fix(summary,tts,practice): survive Gemini 503 and silence the voice
- e7d4b5f	2026-09-23	AUD-4 fix(sources): list apps playing on every output device
- ce96fd2	2026-09-23	AUD-3 fix(live): keep reading Gemini Live after each model turn
- 584a5d8	2026-09-23	AUD-2 fix(coach): survive a Gemini-wide 503 outage via Groq/NVIDIA
- cd999d8	2026-09-23	wip: notebooklm profile guards and interview frame tweaks
- e5c80ac	2026-09-20	AUD-1 fix(microfono): reject takes the endpoint never really delivered
- 1e2dc47	2026-09-20	AUD-1 fix(simulacro): restore the oral practice across every provider failure
## Guía guardada y latencia de voz en Resolver (#40997)

Resolver prioriza una guía no vacía de la cuenta y el cuaderno seleccionados; si no existe, usa FTS local. No consulta NotebookLM al responder. Las dos guías antiguas sin cuenta atribuible no se migraron: sincronizar una vez desde la cuenta correcta para habilitar la prioridad. Se conservaron los índices. Verificación final dirigida: 76 pruebas y gate 0.

Replay PCM (no micrófono físico): cierre de transcripción 2,37 s, primera respuesta visible 3,35 s, final 3,60 s. En la prueba de transcripción, bajar la espera de 650 a 350 ms ahorró 219 ms en una frase fluida, pero partió una pregunta con una pausa de 480 ms. Se mantuvo 650 ms. Apertura, mediana de tres corridas por fase: 2996 → 3564 ms y RSS 107,33 → 107,54 MiB; sin reducción demostrada. En ambas fases hubo 14 consultas de configuración y 1 de catálogo; cero aperturas del índice y cero llamadas a NotebookLM. Queda pendiente verificar el flujo con micrófono real y mejorar la latencia sin perder texto.

La extracción conserva ambas partes de una pregunta compuesta ya transcrita cuando la segunda es una continuación inequívoca, en una sola llamada al coach. No cambia la ventana de 650 ms. Regresión con deltas controlados y 4/4 replays PCM compatibles (sin generación del coach). Verificación independiente: 103 pruebas, 110 subpruebas y gate 0. Cambio de latencia en microsegundos en el extractor; no se verificó aceleración de voz.

Benchmark de voz en streaming con PCM sintético idéntico y bloques de 500 ms: Vosk cerró automáticamente 1,10–1,58 s antes que el cierre actual con Gemini Live en tres casos (fluida, pausa de 480 ms, compuesta). Ambos conservaron las dos partes de la compuesta. Vosk alcanzó 169 MiB de RSS pico; no se midió la primera respuesta visible ni se cambió de motor. Métricas en `scratch/auditext-40997/stream-summary.json`. Falta comparar el flujo completo con voces naturales y ruido.

Benchmark de primera respuesta visible en Tk con DeepSeek Flash (`scratch/auditext-41012/tk.jsonl`, 6/6 corridas, PCM sintético): Rust+Vosk mostró la primera respuesta visible 175–740 ms antes que Gemini Live (fluida 2,79 vs 3,22 s; pausa480 2,86 vs 3,60 s; compuesta 3,39 vs 3,56 s) y la respuesta final 285–1252 ms antes (3,03 vs 3,45 s; 3,20 vs 4,46 s; 3,62 vs 3,91 s).

## Auditext V2 experimental en Rust — Audio/voz (#41012)

Primer crate experimental aislado en `rust/experiments/audio-v2-rust/` (sin tocar V1, `DESIGN.md`, tokens ni `.exe` actual): carga `vosk-model-small-es-0.42` contra `libvosk.dll`, alimenta PCM s16le 16 kHz en bloques de 500 ms y emite NDJSON (`ready`/`partial`/`endpoint`/`no_endpoint`). Verificado: `cargo fmt --check`, `cargo test --locked` (2 passed), `cargo clippy --locked --all-targets -- -D warnings` y `gate.py --changed` (exit 0). En 24 corridas Rust vs Python Vosk (`scratch/auditext-41012/rust-vs-python.jsonl`), el endpoint empató en ±2 ms (1192–1573 ms, dominado por `libvosk.dll`) y Rust bajó `ready_ms` en 160–335 ms (374–405 ms vs 565–720 ms), con 117,6–122,1 MiB RSS pico. Pendiente: corregir medición de RSS/CPU del proceso hijo de Python en `bench.py` y probar con voces reales y ruido ambiente.

## Integración streaming Rust+Vosk con fallback a Gemini Live (#41022)

- `rust/experiments/audio-v2-rust/`: añadido modo `--stream <modelo-vosk>` (`src/pcm.rs` agrega `StreamReader<R>` con arrastre de byte impar; `src/main.rs` agrega `Mode::Stream` / `run_stream` sin pacing artificial, emitiendo NDJSON `ready`/`partial`/`endpoint` multi-turno hasta EOF y conservando el modo replay por archivo). Verificado release con `cargo fmt --check`, `cargo test --locked` (6 passed) y `cargo clippy --locked --all-targets -- -D warnings`.
- `python/infrastructure/services/rust_voice_engine.py` (424 líneas, SRP): descubrimiento de binario/modelo/`libvosk` (con overrides `AUDITEXT_VOICE_ENGINE`, `AUDITEXT_RUST_VOICE_BIN`, `AUDITEXT_VOSK_MODEL_DIR`, `AUDITEXT_VOSK_LIB_DIR`), cliente asíncrono `RustVoiceProcess` y bucle `run_rust_session` con pausa/reanudación/cierre limpio.
- `python/infrastructure/services/interview_live.py` (2216 líneas, net -3): delega a `rust_voice_engine.run_rust_session` en `Resolver`/`Entrevista`/`Examen oral` en español; evita llamar a Gemini Live mientras Rust+Vosk está activo y cae silenciosamente a Gemini Live si falta binario/modelo, falla el arranque, muere el subproceso o el idioma no es español.
- Medición antes/después (mediana de 3 corridas por brazo sobre `fluida.pcm` con coach stubbeado, `scratch/auditext-41022/`): `ready_ms` 1689,67 → 370,40 ms (-78,1%), `endpoint_to_coach_ms` 2587,03 → 1338,64 ms (-48,3%), `first_assist_ms` 2576,35 → 1327,76 ms (-48,5%), `rss_peak_mib` (padre+hijo) 86,68 → 165,53 MiB (+78,85 MiB).
- Soporte `sys.frozen`: `python/infrastructure/services/rust_voice_engine.py` descubre binario/DLLs en `sys._MEIPASS/vosk/bin` y modelo en `sys._MEIPASS/models/vosk/vosk-model-small-es-0.42` (manteniendo overrides por env y fallback dev); `python/infrastructure/services/resolver_material.py` resuelve `.cache/resolver-fts` junto a `sys.executable` (fuera de `_internal`). Activos Vosk persistidos en `.cache/vosk/` (gitignored). Pendiente: validar con micrófono real y ruido ambiente.

## Normalización local de términos ML hablados (#41056)

- `python/infrastructure/services/spoken_metrics.py` (81 líneas, SRP): recupera variantes habladas en español de `F1 score` (`puntuación efe uno`, `efe uno escolar/escor` con contexto de clasificación y `ese uno escort` solo con gate estricto de material con `F1 score` + `clasificación`, preservando pregunta compuesta y `precisión y recall`) más separaciones inequívocas en contexto ML (`retro propagación` → `retropropagación`, `el/del/un sobre ajuste` → `sobreajuste`), sin tocar controles negativos ni abrir SQLite.
- `python/infrastructure/services/interview_live.py` (2219 líneas, net -11 vs HEAD): integra `normalize_spoken_ml_question` en `interpret_question_candidate(..., material=...)` y pasa `self._context` desde `_interpret_or_hold`.
- Benchmark PCM idéntico (`scratch/auditext-41045/before-41056.jsonl` vs `after-41056.jsonl`, 15 casos, SHA256 15/15 iguales, 0 accesos SQLite): `coach_term` 5/10 → 10/10, respuestas útiles reales de DeepSeek (HTTP 200) 8/10 → 10/10 (`f1_native`, `f1_alt`, `f1_comp`, `retro`, `sobre` recuperados), 0 falsos positivos en 5 controles negativos/ambiguos. Suite completa: 681 passed, 7 skipped, 266 subtests passed; `gate.py --changed` exit 0.

## Desplazamiento de la respuesta de Resolver (#41066)

La respuesta principal conserva el renglón superior y su desplazamiento en píxeles al recibir parciales y el final del mismo turno; un turno nuevo empieza en la primera línea. `InterviewFrame` reutiliza el estado del turno de su historial y el escritor Tk con marcas en negrita; no agrega estado, dependencias ni lógica de servicios. Detalles y Transcripción mantienen su comportamiento.

QA offline con SQLite temporal: 68 pruebas pasadas, 1 advertencia; gate `--changed` con salida 0. A 1366×768 y 390×768, el repro mantuvo el índice `20.0` tras el parcial y el final donde antes volvía a `1.0`; el turno siguiente abrió en `1.0`. La caja principal sigue midiendo 23 px a 390, una limitación previa de legibilidad que no se rediseñó. Capturas, muestras y comandos de reproducción en `C:/Users/PC-ASUS/AppData/Local/hermes/cache/scratch/auditext-41066/` (`qa_scroll.py`, `linea_base.jsonl`, `despues.jsonl`, `regresion-despues.log`, `despues-*.png`).

| Apertura hasta Resolver mapeado a 1366 (mediana) | Antes (4 corridas) | Después (5 corridas) |
| --- | ---: | ---: |
| Tiempo (ms) | 3698,96 | 2690,84 |
| RSS (MiB) | 106,077 | 106,395 |
| SELECT / filas de datos leídas en base vacía | 15 / 0 | 15 / 0 |

Muestras descriptivas, sin atribuir variación del arranque al parche. Sin recompilar; ticket abierto.

### Panel único de respuesta (#41066)

Resolver, Entrevista, Examen y Práctica muestran un solo panel (`python/presentation/views/reply_panel.py`, tokens de `design/tokens.py`): rótulo «PARA DECIR» (en práctica «DEVOLUCIÓN DEL PROFESOR»), un par Copiar/Escuchar sobre la respuesta principal, caja principal Segoe UI Semibold 22, divisor y «DETALLES Y EJEMPLOS» («PARA MEJORAR») a 16 con scroll propio. `reply_boxes[0]` y `[1]` siguen apiladas en el mismo panel, sin cambios en streaming, `keep_view`, click derecho ni historial. El paginador dice «Pregunta N de M». La pista de click derecho va en la fila del rótulo de detalles, no en el pie de la maqueta.

Causa de un cuelgue durante el desarrollo: `CTkTextbox.configure(width)` llama a `update_idletasks`, que reentraba en el `<Configure>` del panel y no terminaba (CPU al 100 %). El panel ahora recuerda el último ancho aplicado. `python/tests/test_reply_panel.py` lo cubre (variante sin guarda: no termina en 100 s).

En ventanas de menos de 700 px de alto, Resolver oculta «PREGUNTA ESCUCHADA» (duplica la pregunta detectada) para que la respuesta conserve ≥3 renglones: a 1024×640 la caja principal mide 120 px con 3 renglones visibles (antes 17–33 px).

QA offline, fuera de pantalla: arranque real de `main.py` con respuesta sintética del taxi, 99 latidos `after` en 10 s (hueco máx. 106 ms) y CPU en reposo 0,44 % del total. Apertura a 1366 (3 corridas): 2,1–2,3 s frente a 3,0–3,3 s con el módulo de `HEAD`; RSS 75,6 frente a 77,5 MiB (medido cargando `HEAD` desde scratch, con el resto del WIP). Suite: 713 pasadas, 3 omitidas, 266 subpruebas. Una omisión intermitente por Tcl en la corrida completa afecta a `test_resolver_scroll.py`; pasa aislada. Sin recompilar; ticket abierto.

### Recorte de F1 en Resolver activo (#41093)

Pendiente de instrucciones visuales de Claude Code Sonnet: la cuenta devolvió HTTP 429 por límite semanal. No se cambió la interfaz. En el shell real con datos sintéticos, la respuesta F1 muestra los 4 renglones a 1366×768; a 1024×640 necesita 5 por el ancho disponible y el último queda recortado (solo 2 px en el renglón final, caja de 126 px). A 640 px «Pregunta escuchada» ya está oculta, pero el texto crudo sigue en la transcripción guardable. El subtítulo sigue ocupando espacio en ambas resoluciones.

Línea base (medianas de 3 procesos por tamaño, hasta Resolver mapeado en preparación): 6139 ms / 106,68 MiB a 1366×768 y 5733 ms / 106,88 MiB a 1024×640. El encabezado mide 96 px. Con sidebar real, la primera línea de «Para decir» empieza en Y=394 / Y=302 px desde el área cliente, y la caja de texto mide 894×150 / 693×126 px, respectivamente; fuente Segoe UI Semibold de 22 px en ambas. SQLite temporal: 15 SELECT en ambos tamaños, sin proveedor externo. El probe del shell registró dos `TclError` preexistentes en el callback de redimensionado `_fit_transcripts`; las 58 pruebas focalizadas pasaron y el gate `--changed` devolvió 0. Probe y mediciones en `scratch/auditext-41093/`.

Reintento: Claude Code Sonnet y Claude Sonnet 5.5 vía Antigravity devolvieron 429 por cuota. No hay una especificación visual aprobada para compactar esta zona. Sin cambios de UI ni mediciones posteriores; ticket abierto. Al retomar, medir cuánto sube la primera línea y verificar F1 completo y scroll manual en ambos tamaños sin reducir la letra.

Resolución aplicada (sin cerrar ticket): se eliminó únicamente el subtítulo del encabezado en Resolver (`python/presentation/views/interview_config.py` deja `header_subtitle` vacío en `resolver`; `python/presentation/views/interview_frame.py` omite/desempaca `header_subtitle` cuando está vacío y lo reempaca `after=self._header_bar` al cambiar a `practica_oral`, preservando Práctica oral y Entrevista). Medición con `scratch/auditext-41093/probe.py` (3 corridas por tamaño, SQLite temporal): el encabezado bajó de 96 a 58 px (-38 px recuperados) y `upper_height` de 392→354 px (1366×768) y 300→262 px (1024×640); la caja principal creció de 150→175 px y 126→151 px con `yview=[0.0, 1.0]` y F1 completo visible en ambos tamaños sin cambiar la fuente (`Segoe UI Semibold -22`) ni las consultas SQLite (15 SELECT). Pruebas focalizadas: 61 passed (`test_unified_resolver_tab.py`, `test_resolver_ui.py`, `test_reply_panel.py`, `test_resolver_scroll.py`); `gate.py --changed` exit 0.

### Layout aprobado de Resolver en dos columnas (#41104)

Se reorganizó la vista activa de Resolver/Entrevista/Práctica en `python/presentation/views/reply_panel.py` y `python/presentation/views/interview_frame.py` usando exclusivamente los tokens vigentes de `design/tokens.py` (sin tocar `DESIGN.md` ni `design/tokens.py`): encabezado compacto sin subtítulo en Resolver, tarjeta compacta `PREGUNTA DETECTADA` arriba (con `wraplength` guardado contra `<Configure>`), y cuerpo en dos columnas (`2:1`). La columna izquierda/centro (`main_card`, `P.surface`) da protagonismo a `PARA DECIR` (`DEVOLUCIÓN DEL PROFESOR` en práctica) en `Segoe UI Semibold 22` con controles `Copiar`/`Escuchar`, scroll manual `keep_view` intacto y guarda de ancho contra bucles `<Configure>`. La columna derecha secundaria (`side_frame`, `P.sunken`) apila `IDEAS CLAVE` en viñetas verticales, `DETALLES Y EJEMPLOS` (`PARA MEJORAR` en práctica) con scroll propio independiente, y `PREGUNTA ESCUCHADA` (`transcripts_frame`) en segundo plano al pie sin robar alto a la respuesta (eliminando el binding `_fit_transcripts` en `winfo_toplevel` que disparaba `TclError` al destruir).

Medición offline (`scratch/auditext-41104/probe_41104.py`, `alpha=0`, SQLite temporal, 15 SELECT antes y después; capturas `impl-1366.png` e `impl-1024.png` en `scratch/auditext-41104/`):
- **1366×768**: apertura 5092→5387 ms, RSS 106,64→107,28 MiB, encabezado 58→48 px, inicio respuesta (`upper_height`) 354→235 px, caja principal `894×175`→`676×478` px (`yview=[0.0, 1.0]`, F1 completo en 5 líneas), panel derecho `370×582` px (`detail` `332×318` px, `heard` `338×54` px), `callbacks=[]`.
- **1024×640**: apertura 4659→5028 ms, RSS 106,66→107,06 MiB, encabezado 58→48 px, inicio respuesta 262→235 px, caja principal `704×151`→`448×350` px (`yview=[0.0, 1.0]`, F1 completo en 7 líneas), panel derecho `256×454` px (`detail` `207×190` px con scroll propio `yview=[0.0, 0.61]`, `heard` `224×54` px), `callbacks=[]`.

Verificación: 61 focalizadas passed (`test_reply_panel.py`, `test_resolver_scroll.py`, `test_unified_resolver_tab.py`, `test_resolver_ui.py`), suite completa `719 passed, 2 skipped, 277 subtests passed`, `gate.py --changed` exit 0 y `git diff --check` limpio. Sin recompilar `.exe`; ticket `#41104` abierto.

### Resolver Rust (#41127 — Día 1)

Se creó el crate nativo `rust/` (`eframe`/`egui` 0.31 con backend `glow`, toolchain `rustc 1.96.0 x86_64-pc-windows-gnu`) con arquitectura por capas: `domain/` (`Turn`, `SessionStatus`, `ResolverState` con guarda monotónica `turn_id` `#41121`, canales `crossbeam-channel` `UiEvent`/`AppCommand`, datos de ejemplo F1-score y streaming simulado detrás de `--demo`) y `ui/` (`tokens.rs` replicando `DESIGN.md`/`design/tokens.py` sin modificarlos, carga de `Segoe UI`/`Semibold`/`Bold` desde `C:/Windows/Fonts`, parser de `**negrita**` inline en `rich_text.rs` y `ResolverApp` con repaint únicamente por evento). Layout aprobado `#41104` en ventana mínimo `1024×640`: cabecera compacta de 46 px («Resolver preguntas» sin subtítulo, estado, `Pausar`/`Detener`), `PREGUNTA DETECTADA` arriba y 2 columnas `2:1` (`PARA DECIR` ~22 px Semibold con `Copiar` funcional, `Escuchar` deshabilitado y `ScrollArea` `stick_to_bottom(false)` a la izquierda; `IDEAS CLAVE`, `DETALLES Y EJEMPLOS` con scroll propio y `PREGUNTA ESCUCHADA` abajo a la derecha). Se agregó `rust/target/` a `.gitignore` y la configuración F5 «Resolver Rust» en `.vscode/launch.json` + `.vscode/tasks.json`.

| Métrica (release fuera de pantalla `pos=-3000,0`) | Python (`#41104` / `AudioText.exe`) | `resolver-rs.exe` (Día 1) |
| --- | ---: | ---: |
| Arranque hasta primer frame (ms) | ~5028–5387 (7610 empaquetado) | 311,4–342,2 (990,9 frío) |
| RSS en reposo (MiB) | ~107,1–107,3 (116,5 empaquetado) | 98,46–100,38 |
| CPU en reposo (10 s) | — (polling 100 ms + COM 3 s) | 0,000 % (0,0000 s) |
| Tamaño del ejecutable (MiB) | 26,34 (+ 1150,08 `_internal`) | 3,11 |

Verificación: `cargo test` (6 passed, 0 failed), `cargo clippy --all-targets -- -D warnings` (0 warnings), `cargo build --release` ok, capturas `dia1-1366.png` (`1366×768`, columnas `870/436` px = `2.0:1`) y `dia1-1024.png` (`1024×640`, columnas `653/327` px = `2.0:1`) en `C:/Users/PC-ASUS/AppData/Local/hermes/cache/scratch/auditext-resolver-rust/` con todos los tokens RGB verificados y sin procesos vivos al finalizar; `gate.py --changed` exit 0.

### Resolver Rust (#41127 — Día 2)

Se completó el pipeline de audio en `rust/src/audio/` (WASAPI loopback, resampleo lineal a 16 kHz mono `i16` y `SilenceGate` con hangover) y el puente STT en `rust/src/stt/` (`config.rs`, `process.rs` con `auditext-audio-v2.exe --stream` y `CREATE_NO_WINDOW`, `session.rs` con `--pcm-input` / `AudioSource::Loopback`, `Pausar`/`Reanudar` y `Detener`). Se colapsaron los 4 `if` anidados señalados por Clippy (`audio/loopback.rs`, `stt/config.rs`, `stt/process.rs`, `stt/session.rs`).

| Métrica (release `pos=-3000,0`, `resolver-rs.exe` 3,23 MiB) | `resolver-rs.exe` | `auditext-audio-v2.exe` (hijo) |
| --- | ---: | ---: |
| Arranque hasta primer frame (ms) | 254,87–309,84 | — |
| Reposo estático 10 s (`--static-sample`): RSS / CPU 1-core | 98,50–98,59 MiB / 0,000 % (0,0000 s) | — |
| Reposo vivo 10 s (loopback en silencio): RSS / CPU 1-core | 99,93–100,00 MiB / 0,625 % (0,0625 s) | 105,83 MiB / 0,000 % (0,0000 s) |
| Stream PCM 30 s (`control_agua.pcm`): RSS mín–máx / CPU 1-core | 92,23–100,54 MiB / 0,104 % (0,0312 s) | 115,76–116,74 MiB / 1,978 % (0,5938 s) |

Verificación: `cargo clippy --all-targets -- -D warnings` (0 warnings), `cargo test` (15 passed, 0 failed), `cargo build --release` ok, `gate.py --changed` exit 0 y `git diff --check` limpio. Capturas en `C:/Users/PC-ASUS/AppData/Local/hermes/cache/scratch/auditext-resolver-rust/`: `dia2-1366.png` (`1366×768`, columnas `872`/`438` px, `bottom_y=757`, margen inferior `10` px, delta `0` px) y `dia2-1024.png` (`1024×640`, columnas `655`/`329` px, `bottom_y=629`, margen inferior `10` px, delta `0` px); borde inferior de `PREGUNTA ESCUCHADA` visible y sin procesos vivos al finalizar. Pendiente Día 3: detector de preguntas, cliente LLM con streaming hacia `PARA DECIR`/`IDEAS CLAVE`/`DETALLES Y EJEMPLOS` y botón `Escuchar` (TTS).

### Resolver Rust (#41127 — Días 5–7)

- Día 5: flujo de voz, detección y respuesta en la UI. El replay PCM de «¿qué es la función de utilidad?» recorre Vosk, detector, coach y render sin usar micrófono ni parlantes.
- Día 6: RAG sobre los índices SQLite locales en solo lectura, selector de materia y persistencia de la selección en `resolver-config.json`. El cambio de materia y los fallos se notifican por eventos de sesión.
- Día 7: `Escuchar` usa SAPI5 en un hilo que se inicia bajo demanda; `Detener voz` cancela la lectura. El historial navega hasta 20 turnos y muestra el contenido del turno seleccionado. No incluye lectura de palabras por clic derecho.

### Resolver Rust (#41127 — Día 8)

Cada turno completado se guarda como una fila de texto en `transcripciones`, la misma tabla de Historial de Python, sin audio ni tablas nuevas. `history.rs` delega el `INSERT` a un hilo dedicado y espera sus escrituras pendientes al cierre normal. Al abrir una sesión real, precarga hasta 20 turnos de Resolver Rust en solo lectura, del más nuevo al más viejo en SQL mediante el índice único de `file_path`; la UI muestra el más reciente y conserva la navegación. Los registros de sesión de Python siguen disponibles en su Historial: no se interpretan como turnos estructurados de Rust. `AUDITEXT_DB` permite usar otra base; en el checkout, el valor predeterminado es `E:/Auditext/auditext.db`.

### Resolver Rust (#41127 — Paquete portable)

`rust/scripts/package_resolver.ps1` (y la tarea VS Code «Empaquetar Resolver» en `.vscode/tasks.json`) compila `resolver-rs` en `--release` y arma el paquete autocontenido en `dist/windows/Resolver/` (ignorado por Git bajo `dist/`), sin dependencia de Python: `resolver-rs.exe` (6,36 MiB), `auditext-audio-v2.exe` (1,45 MiB), DLLs de Vosk/runtime (`libvosk.dll` + MinGW, 51,54 MiB) y `models/vosk/vosk-model-small-es-0.42/` (57,49 MiB); total 20 archivos / 116,84 MiB. El descubrimiento de rutas prioriza el directorio del ejecutable (binario STT, `libvosk.dll`, `models/vosk/`, `.env`, `resolver-fts/`, `auditext.db`) y luego el checkout del repo (F5 intacto); `AUDITEXT_DB` y `AUDITEXT_RESOLVER_INDEX_DIR` siguen funcionando como overrides. Nunca se copia `.env` al paquete: si falta junto al exe y en ancestros, la app abre sin crashear y muestra el aviso existente.

Cómo empaquetar y correr:
- Empaquetar: `powershell.exe -NoProfile -ExecutionPolicy Bypass -File rust/scripts/package_resolver.ps1` (o tarea «Empaquetar Resolver»).
- Correr: `dist/windows/Resolver/resolver-rs.exe` desde cualquier directorio (opcionalmente colocando `.env` junto al exe si se mueve fuera del repo).

Verificación fuera del repo (cwd en scratch, `AUDITEXT_DB` temporal, `--pcm-input pregunta_utilidad.wav --pcm-once`): primer frame `457,52 ms`, RSS pico `208,48 MiB`, detección `1,5 ms`, RAG `3,74 ms` (`1798` chars), respuesta completada (`[pipeline] completed`, `DeepSeek`, `ttft=752 ms`, `end_to_end=1560,2 ms`), captura `pkg.png` verificada; `cargo test` (52 passed), `cargo clippy --all-targets -- -D warnings` (0 warnings), `gate.py --changed` exit 0 y `git diff --check` limpio.

### Migración a Rust — Fase 0 (#41183: shell multipantalla + Ajustes)

`resolver-rs` pasó a ser shell multipantalla manteniendo Resolver intacto: barra lateral izquierda colapsable (`rust/src/ui/nav.rs`, auto-colapso por debajo de `860 pt`, 8 entradas en el mismo orden de Python; las 6 pendientes deshabilitadas con tooltip «Todavía en la app de Python»), router `Screen` (`Resolver` / `Ajustes`) en `ui/app.rs` sin reiniciar audio ni perder estado al navegar, pantalla real de Ajustes (`ui/settings.rs`: ruta de `auditext.db`, carpeta de índices, motor STT/modelo Vosk, estado presente/falta de claves sin exponer valores, versión y botón «Abrir carpeta de datos»), flag CLI `--screen <resolver|ajustes>` y test de esquema compartido contra `rust/tests/fixtures/python_schema.sql` (`history/tests.rs`).

| Caso E2E (release, `pos=-3000,0`) | Primer frame | RSS pico árbol (proceso) | Resultado |
| --- | ---: | ---: | --- |
| Línea base pre-fase 0 (`1366×768`, escala `1`) | `212,96 ms` | `256,64 MiB` | `[pipeline] completed` |
| Resolver `1366×768`, escala `1` | `175,77 ms` | `252,22 MiB` (`128,45 MiB`) | `[pipeline] completed` |
| Resolver `1366×768`, escala `1,25` | `234,46 ms` | `252,18 MiB` (`128,20 MiB`) | `[pipeline] completed` |
| Resolver `1024×640`, escala `1` | `215,14 ms` | `248,44 MiB` (`124,64 MiB`) | `[pipeline] completed` |
| Resolver `1024×640`, escala `1,25` | `249,37 ms` | `249,85 MiB` (`126,08 MiB`) | `[pipeline] completed` |
| Ajustes `1366×768`, escala `1` | `229,13 ms` | `111,23 MiB` (`111,23 MiB`) | OCR verificado, 0 secretos |
| Ajustes `1024×640`, escala `1` | `190,60 ms` | `105,95 MiB` (`105,95 MiB`) | OCR verificado, 0 secretos |

Verificación: `cargo test` (58 passed), `cargo clippy --all-targets -- -D warnings` (0 warnings), `gate.py --changed` exit 0 y `git diff --check` limpio.

### Migración a Rust — Fase 1 (#41183: pantalla En vivo)

Se incorporó la pantalla nativa **En vivo** (`rust/src/live/` + `rust/src/ui/live/`), habilitada en la barra lateral (`nav.rs`) y el router (`app.rs`, flag `--screen envivo`), reutilizando la captura WASAPI loopback/selector «Escuchar desde» (`audio/loopback.rs`, `audio/sources.rs`), Vosk STT (`stt/process.rs`, `stt/config.rs`) y la tabla compartida `transcripciones` de `auditext.db`:

- **Controles y métricas:** Iniciar / Pausar / Reanudar / Detener, Limpiar, abrir carpeta de grabaciones, selector de fuente con actualización, cronómetro (`MM:SS` / `HH:MM:SS`) y contador de palabras.
- **Memoria acotada:** `live/buffer.rs` (`TranscriptBuffer`) mantiene acotada la vista en memoria (`64 KiB` con autoscroll) y vuelca los segmentos confirmados a un archivo spool temporal en disco que se lee completo al guardar y se borra en `Drop`.
- **Persistencia compatible con Python:** al detener, `live/storage.rs` guarda una fila en `transcripciones` (`file_path`, `file_name`, `duration`, `transcription`, `summary=''`, `language='es'`) y opcionalmente un `.txt` en la carpeta de salida (`AUDITEXT_LIVE_DIR` o `~/Documents/LiveTranscribe`), sin contaminar el historial de turnos de Resolver.
- **Exclusión mutua de captura:** si Resolver está escuchando, En vivo no abre una segunda captura simultánea; muestra aviso y acción directa «Detener Resolver e iniciar». Al arrancar con `--screen envivo`, Resolver inicia detenido.

| Caso E2E (release, `pos=-3000,0`) | Primer frame | RSS pico árbol (proceso) | Resultado |
| --- | ---: | ---: | --- |
| En vivo `1366×768` (`pregunta_utilidad.wav`) | `180,84 ms` | `221,48 MiB` (`113,62 MiB`) | `+1` fila en `transcripciones` (`17 -> 18`), `1` TXT, OCR verificado |
| En vivo `1024×640` (`consigna_nominal.wav`) | `179,83 ms` | `242,57 MiB` (`113,44 MiB`) | `+1` fila en `transcripciones` (`17 -> 18`), `1` TXT, OCR verificado |
| Resolver `1366×768` (`pregunta_utilidad.wav`) | `194,00 ms` | `246,99 MiB` (`130,31 MiB`) | `[pipeline] completed` (`DeepSeek`, `end_to_end=1849,5 ms`), OCR verificado |

Verificación: `cargo test` (69 passed, incluyendo tests nuevos de `live::buffer` y `live::storage`), `cargo clippy --all-targets -- -D warnings` (0 warnings), `cargo build --release` limpio y `gate.py --changed` exit 0.

### Migración a Rust — Fase 2 (#41183: pantalla Historial y paridad de exports)

Se incorporó la pantalla nativa **Historial** (`rust/src/ui/history_screen/`) junto con el módulo de exportación (`rust/src/export/`), habilitada en la barra lateral (`nav.rs`) y el router (`app.rs`, flag `--screen historial`):

- **Listado paginado, búsqueda y borrado (`store.rs`, `worker.rs`, `list.rs`, `detail.rs`):** consultas paginadas de 50 registros sobre `transcripciones`, búsqueda con escape de comodines `LIKE` y eliminación de registros y mensajes de chat asociados en hilo dedicado sin bloquear la UI. En E2E (`--screen historial` con copia de DB) mostró 17 registros con consulta de `0,8–1,1 ms`.
- **Exportación TXT / SRT / VTT / DOCX (`export/mod.rs`, `export/docx_writer.rs`):** exportación con diálogo nativo de Windows (`GetSaveFileNameW`), respaldo a texto plano cuando no hay marcas de tiempo en SRT/VTT y generación de DOCX con `docx-rs`.
- **Paridad verificada contra Python:** `rust/tests/fixtures/exports/` (`case1_mmss`, `case2_hmmss`, `case3_plain`, generados desde `python/presentation/controllers/files/exports.py`) validan paridad byte a byte en TXT/SRT/VTT (normalizando únicamente fin de línea CRLF de `open(..., "w")` en Python sobre Windows frente a LF de `std::fs::write` en Rust) y paridad de párrafos `w:t` extraídos del ZIP (`word/document.xml`) en DOCX.
- **Pendiente:** reproducción de audio integrada en Historial (sigue pendiente junto con las pantallas restantes aún en Python).

Verificación: `cargo test` (70 passed), `cargo clippy --all-targets -- -D warnings` (0 warnings), `cargo build --release` OK, `gate.py --changed` exit 0 y `git diff --check` limpio.

### Migración a Rust — Fase 3 (#41183: Probar micrófono)

`--screen microfono` abre el selector WASAPI, el medidor RMS/pico con actualizaciones por evento limitadas a una cada 33 ms, la grabación de 5 s, la reproducción WAV y la transcripción local con Vosk. `audio/mic.rs` maneja audio y el WAV temporal; `ui/mic_test/` separa diagnóstico puro, worker y vista. Si falla Vosk, la grabación sigue disponible. Al salir se cancela la prueba; `--pcm-input` no accede a un dispositivo ni guarda una preferencia. Paridad con Python: señal media mínima `0,0001`, duración mínima `80 %`, mensajes de silencio/corte y escala del medidor. El aviso de RMS bajo (`0,015`) y el de saturación (`0,98` de pico) son diagnósticos adicionales: la vista Python consultada no los distingue.

| Release, replay fuera de pantalla, escala 1 | Primer frame antes → después (ms) | RSS pico app antes → después (MiB) | RSS pico árbol antes → después (MiB) |
| --- | ---: | ---: | ---: |
| Micrófono 1366×768 | 341,47 → 185,99 | 204,18 → 130,61 | 314,71 → 247,84 |
| Micrófono 1024×640 | 184,15 → 179,85 | 118,93 → 120,48 | 240,53 → 240,63 |
| Resolver 1366×768 | — → 178,79 | — → 141,32 | — → 265,12 |

Una corrida por tamaño y versión; el «antes» es el WIP tras destrabar compilación, no una medición de mejora causal. Vosk reconoció «qué es la función de utilidad» (RMS `0,0880`, pico `0,53`) y Resolver completó el turno con DeepSeek (`1458,5 ms`). Capturas y OCR: `scratch/auditext-resolver-rust/fase3-tjqd9eea/`. Sin micrófono ni parlantes reales; falta probar ambos con hardware. No se perfiló SQLite.

`cargo test`: 86 pasaron; Clippy estricto y release: código 0. En el WIP de Archivos se corrigieron `E0282` (`src/files/engine.rs:94`) y `E0689` (`src/ui/files/view.rs:41`), y se consumió `FileFailed.total` para que el lint estricto no falle. Vendor, configuración y dependencias quedaron intactos; `vendor/whisper-rs-sys/build.rs:137` aún emite `unused_mut`. Ejecutar Cargo desde `rust/` para cargar su `.cargo/config.toml`.

### Migración a Rust — Fase 4 (#41183: Archivos)

Archivos procesa la cola con Whisper local (`ggml-small-q8_0.bin`, WAV/MP3 y otros formatos vía Symphonia) y guarda cada transcripción en el Historial compartido. El worker carga el modelo una sola vez; el CLI carga una vez por proceso. El VAD de energía conserva pausas del habla de hasta 1,5 s dentro del tramo, evitando repetir ventanas de inferencia para pausas cortas y manteniendo las marcas de tiempo del audio original. El motor usa greedy (`beam=1`) y en Windows toma hasta 8 núcleos físicos; `AUDITEXT_WHISPER_THREADS` permite ajustar el número de hilos.

| Corpus del spike, segundos de decodificación + inferencia | Rust antes | Rust después | Python |
| --- | ---: | ---: | ---: |
| `corto_10s.wav` | 6,209 | 2,376 | 2,104 |
| `largo_60s.wav` | 25,416 | 9,686 | 16,890 |
| `tecnico_25s.mp3` | 10,855 | 5,822 | 5,983 |
| **Total** | **42,480** | **17,884** | **24,977** |
| WER global (275 palabras) | 12,73 % | 14,18 % | 13,09 % |
| RAM pico (MiB) | 702,3 | 670,4 | 707,0 |

Una corrida por perfil en Ryzen 7 8840HS (8 núcleos, 16 hilos), con copias SQLite. `METRICS_JSON.elapsed_s` no incluye cargar el modelo (0,426 → 0,345 s para los tres procesos) ni guardar; el tiempo de pared de los tres CLI bajó de 43,265 a 19,016 s. WER calculado con `wer_util.py` del spike; el corpus es sintético y no representa todos los audios. Evidencia: `scratch/auditext-41183-f4/`.

### Migración a Rust — Fase 5 (#41183: pantalla Entrevista y simulador)

Se incorporó la pantalla nativa **Entrevista** (`rust/src/interview/` + `rust/src/ui/interview/`), habilitada en la barra lateral (`nav.rs`) y el router (`app.rs`, flag `--screen entrevista`). Combina dos flujos: entrevista en vivo asistida por coach + Vosk (guarda la transcripción en `transcripciones` con prefijo `entrevista-rust:`) y simulador/práctica oral adaptativa (`SimulationSession`, `SimulationType::{Interview, Academic}`, recuperación de JSON truncado en `parsing.rs`, pistas, reintento acotado y dictado por micrófono en `mic.rs`).

| Caso E2E (release, `pos=-3000,0`, `scale=1`, `pregunta_utilidad.wav`) | Primer frame | RSS pico proceso (árbol) | Resultado |
| --- | ---: | ---: | --- |
| Entrevista `1366×768` | `521,21 ms` | `137,59 MiB` (`261,70 MiB`) | `[pipeline] completed` (`DeepSeek`, `end_to_end=2035,0 ms`), `+1` fila en copia SQLite (`17 -> 18`), OCR verificado |
| Entrevista `1024×640` | `284,40 ms` | `130,99 MiB` (`255,02 MiB`) | `[pipeline] completed` (`DeepSeek`, `end_to_end=1874,3 ms`), `+1` fila en copia SQLite (`18 -> 19`), OCR verificado |
| Resolver `1366×768` | `266,15 ms` | `139,47 MiB` (`263,53 MiB`) | `HISTORY_PRELOADED=8`, `[pipeline] completed` (`DeepSeek`, `end_to_end=1244,0 ms`), `+1` fila (`19 -> 20`), OCR verificado |

Verificación: `cargo clippy --all-targets -- -D warnings` (0 warnings), `cargo test interview::` (12 passed con paridad contra `python/tests/test_interview_simulation.py`), `cargo build --release` OK, `E:/Auditext/auditext.db` intacta (17 filas). Evidencia y capturas en `C:/Users/PC-ASUS/AppData/Local/hermes/cache/scratch/auditext-rust-f5/`.

### Migración a Rust — Fase 6 (#41183: pantalla Diligencia)

Se incorporó la pantalla nativa **Diligencia** (`rust/src/diligence/` + `rust/src/ui/diligence/`), habilitada en la barra lateral (`nav.rs`) y el router (`app.rs`, flag `--screen diligencia`):

- **Escaneo, metadatos y transcripción A/B (`metadata.rs`, `ui/diligence/mod.rs`):** carga de carpetas con audios `B-*` (`.wav`/`.mp3`) y sidecars `.txt` (UTF-8 o Windows-1252) ordenados cronológicamente, reutilizando `files/worker.rs` (`FilesWorker`) para transcribir turnos A/B con Whisper local.
- **Reglas locales y Ollama opcional (`rules.rs`):** clasificación de llamadas (Negativo / Revisar / Transcribir) por palabras clave y duración con paridad `12/12` casos iguales a `python/infrastructure/services/call_analysis.py`, más sugerencia opcional vía Ollama (`127.0.0.1:11434`); con Ollama apagado emite aviso claro en `2 s`.
- **Informe Word y paridad (`report.rs`, `parity.rs`):** exportación de diligencia DOCX A4 vía `export/docx_writer.rs` con `51/51` párrafos iguales a Python; verificación automatizable mediante el flag `--diligence-parity`.

| Caso E2E (release) | Primer frame | Resultado |
| --- | ---: | --- |
| Diligencia `1366×768` | `290 ms` | Render inicial, clasificación y export verificados |
| Diligencia `1024×640` | `260 ms` | Render inicial responsivo verificado |

### Migración a Rust — Fase 7 (#41183: importar NotebookLM)

`rust/src/notebook_import/` + `rust/src/ui/notebook_import/`. Sigue usando el CLI externo `nlm` (`.venv/Scripts/nlm.exe`) como proceso hijo sin consola, con timeouts y cancelación. Se abre con el botón **Importar** de Resolver, con **Importar desde NotebookLM** en Ajustes o con `--open-import`.

- **Índice FTS5 con el mismo formato que Python** (`source`, `chunk`, `chunk_fts`, `catalog.sqlite3`): test `parity_index_matches_python_schema_rows_and_five_searches` compara esquema, filas y 5 búsquedas.
- **Modo headless:** `--list-notebooks`, `--import-notebook <id> --subject <nombre> [--profile] [--index-dir] [--refresh]`.
- **Prueba real (en un directorio de índice aparte):** listar cuadernos tardó 3,8 s. Importar *Arquitectura Web* tardó 38 s (10/10 fuentes, 168 fragmentos, 0 errores). Con ese índice, `resolver_material.local_subjects` de Python ve la materia y `ResolverMaterial.retrieve` devuelve 1498 caracteres. Los índices reales no se tocaron.
- `cargo test` 111 passed, clippy 0, gate 0.

### Refactor de entrevistas en Python

`python/presentation/views/interview/`: 13 módulos de hasta 397 líneas y fachada `interview_frame.py` de 372. `python/infrastructure/services/live_interview/`: 10 módulos de hasta 361 líneas y fachada `interview_live.py` de 198. Verificación previa informada para el refactor: 764 pruebas pasadas y gate 0; no se volvió a ejecutar la suite Python en este lote de Rust.

## Decisiones

- `docs/decisions/001-separate-interview-experience.md`: separar Entrevista de En vivo como experiencia principal independiente, reutilizando infraestructura compartida; figura como propuesta en el ADR.
- `docs/decisions/002-orden-de-modelos-por-cuota-real.md`: ordenar respaldos de modelos Gemini por cuota/disponibilidad medida, no por versión.

## Pasos que fallaron

- `.venv` anterior apuntaba a un intérprete inexistente (se reemplazó; quedó respaldado como `.venv_old`, ignorado por Git).
- La primera ejecución de pytest falló con `No module named pytest` porque pytest no está en `requirements.txt`; instalado aparte en el venv y la suite terminó con 514 passed.
- La envoltura externa informó timeout al cerrar, aunque pytest ya había reportado 100% y resumen final. No hubo fallos de tests.

## Próximos pasos

- Mantener `.venv`/requirements alineados y considerar declarar pytest como dependencia de desarrollo documentada.
- Retomar el ADR 001 cuando se priorice separar la experiencia Entrevista.
- Ejecutar build/QA manual de la interfaz en un entorno de escritorio cuando cambien componentes GUI.
- Rust: resolver los 46 hallazgos pendientes de `logs/AUDITORIA-RUST.md` y agregar microinteracciones (spinner de carga, toasts, animaciones cortas), con diseño de Claude antes de implementar.
- Fase 8: retirar una pantalla de Python solo cuando Jonatan la probó en Rust.

## Persistencia

SQLite usa modelos SQLAlchemy 2 (ORM, sin SQL a mano) y sesiones por operación en `python/infrastructure/persistence/`; `create_all` conserva el esquema existente y crea tablas e índice faltantes. El historial mantiene la interfaz `get_all()` existente. El catálogo de materias de Resolver (`catalog.sqlite3`, tabla `notebook`) también usa SQLAlchemy en `resolver_material.py`. Excepción documentada: las búsquedas FTS5 (`chunk_fts ... MATCH`) de `notebook_ingest.py` y `notebook_lexical.py` siguen en SQL porque el ORM no modela tablas virtuales FTS5.
