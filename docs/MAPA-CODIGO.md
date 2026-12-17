# Mapa del código de AudioText

Guía rápida en castellano para ubicar cada módulo del proyecto y saber dónde mirar cuando algo falla.

## 1. Arquitectura en capas

La app Python vive en `python/` y separa la interfaz gráfica de los servicios externos y el dominio puro. La app nativa (`eframe/egui`) vive en `rust/`. Ambas usan los datos en la raíz de `E:/Auditext`: `python/core/paths.py` resuelve `AUDITEXT_HOME`, el ejecutable empaquetado o la raíz del repo; `rust/src/paths.rs` prueba `AUDITEXT_HOME`, la carpeta del ejecutable y las carpetas superiores.

```text
Python (Tkinter)
  python/presentation/        (vistas, controles, drenado de colas UI)
        │
        ▼
  python/infrastructure/      (audio, STT, proveedores IA, RAG local, TTS, SQLite)
        │
        ▼
  python/core/domain/         (entidades puras, interfaces y errores; sin I/O)

─────────────────────────────────────────────────────────────────────────────
Rust (nativo, carpeta aparte)
  rust/src/     (ui -> stt/detector -> coach/rag -> audio/tts/history)
```

## 2. Módulos por carpeta

### rust/src/files y ui/files

| Módulo | Qué hace |
| --- | --- |
| `files/cli.rs` | `--transcribe-file` imprime `METRICS_JSON` y guarda el resultado. Para pruebas, definir `AUDITEXT_DB` con una copia SQLite. `elapsed_s` excluye carga del modelo y escritura. |
| `files/config.rs`, `files/mod.rs` | Encuentran el modelo portable o de desarrollo y definen los parámetros compartidos: greedy y hasta 8 núcleos físicos en Windows, ajustables con `AUDITEXT_WHISPER_THREADS`. |
| `files/decode.rs`, `files/vad.rs`, `files/engine.rs` | Decodifican a 16 kHz mono, conservan pausas de hasta 1,5 s en el tramo y ejecutan Whisper respetando las marcas de tiempo del audio original. |
| `files/worker.rs`, `files/storage.rs` | Procesan el lote en un hilo con un solo modelo y guardan cada transcripción en `transcripciones`. |
| `ui/files/` | Cola, estado, vista y exportación; prueba de UI con `--screen archivos --queue-file <ruta>`. |

Corpus sintético #41183: 42,480 → 17,884 s y WER 12,73 → 14,18 % en Rust; Python 24,977 s y 13,09 %. Detalle y alcance en `BLUEPRINT.md`.

### python/presentation/views/interview
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `__init__.py` | Módulos internos de la vista de entrevista, resolver y práctica oral. | 1 |
| `active_view.py` | Construcción de la vista activa: barra superior, pregunta, respuestas y transcripción. | 206 |
| `audio_sources.py` | Descubrimiento y selección de fuentes de audio del sistema y micrófonos. | 68 |
| `constants.py` | Constantes de configuración y dependencias inyectadas de InterviewFrame. | 46 |
| `context_manager.py` | Persistencia y selección de modo, idioma y contexto escrito/CV. | 243 |
| `history_panel.py` | Navegador y ventana de historial de turnos Q&A durante la sesión. | 268 |
| `live_presenter.py` | Drenado de colas del worker, render de respuestas del coach, copiar y TTS. | 195 |
| `notebook_controller.py` | Gestión de cuentas, materias y sincronización de NotebookLM y fuentes de contexto. | 397 |
| `prep_view.py` | Construcción del encabezado, preparación, cierre y adaptación por modo. | 330 |
| `session_persistence.py` | Armado de transcripciones y guardado/descarte de sesiones en Historial. | 219 |
| `session_runner.py` | Ciclo de vida de la sesión: inicio, pausa, detención, cierre y reinicio. | 225 |
| `simulation_controller.py` | Flujo principal del simulacro de entrevista y práctica oral con profesor IA. | 340 |
| `simulation_pacing.py` | Lectura por voz (TTS), barge-in y temporizadores del simulacro/práctica oral. | 190 |

### python/presentation/views/shell
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `__init__.py` | Módulos internos del shell principal y la pestaña Archivos. | 1 |
| `files_controls.py` | Controles de idioma, botones de acción y barra de progreso de Archivos. | 211 |
| `files_layout.py` | Ajuste responsivo en 1 o 2 columnas de la pestaña Archivos. | 117 |
| `files_player.py` | Tarjeta de reproducción de audio, barra de progreso y atajos de teclado. | 227 |
| `files_summary.py` | Resumen con IA y modal de chat sobre la transcripción de archivos. | 197 |
| `files_view.py` | Construcción de la pestaña Archivos: cola de audios, texto, opciones y acciones. | 264 |
| `sidebar.py` | Barra lateral de navegación, estado activo y colapso del shell. | 126 |
| `theme.py` | Paleta de colores y estilos ttk compartidos del shell principal. | 46 |

### python/presentation/views/historial
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `__init__.py` | Módulos internos de la vista Historial de transcripciones. | 1 |
| `actions.py` | Acciones de resumen IA, copia, exportación, renombrado y borrado en Historial. | 221 |
| `cards.py` | Tarjetas laterales y selección de registros en la vista Historial. | 198 |
| `detail_view.py` | Construcción de la interfaz y panel de detalles de Historial. | 283 |
| `layout.py` | Layout responsivo de 1 y 2 columnas para la vista Historial. | 64 |
| `theme.py` | Paleta de colores y constantes compartidas de la vista Historial. | 26 |

### python/presentation/views/live
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `__init__.py` | Módulos internos de la vista Transcripción en vivo. | 1 |
| `actions.py` | Resumen IA y guardado de grabaciones en disco e historial para En vivo. | 187 |
| `session.py` | Descubrimiento de fuentes de audio y drenado de colas de la sesión en vivo. | 138 |
| `ui.py` | Construcción de la interfaz y layout responsivo de Transcripción en vivo. | 295 |
| `waveform.py` | Ecualizador de barras y línea de tiempo en vivo sobre Canvas. | 146 |

### python/presentation/controllers/files
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `__init__.py` | Módulos internos de cola de archivos, exportaciones y runner de transcripción. | 1 |
| `exports.py` | Exportación de transcripciones (TXT/DOCX/SRT/VTT), resúmenes y copia de audio. | 241 |
| `media_queue.py` | Conversión a WAV, duración de audio, gestión de cola y contador de palabras. | 168 |
| `transcription_runner.py` | Worker en segundo plano de transcripción por lotes y sincronización con Tk. | 356 |

### python/presentation/views_web/bridge
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `__init__.py` | Módulos internos de estado y persistencia del puente pywebview de Entrevista. | 1 |
| `persistence.py` | Registro de sesiones en Historial y persistencia de ajustes de Entrevista. | 106 |
| `state.py` | Constantes, portapapeles, dispositivos, drenado de colas y snapshots JSON. | 275 |

### python/infrastructure/services
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `__init__.py` | Paquete de servicios de infraestructura de AudioText. | 1 |
| `call_analysis.py` | Sugerencia de clasificación de llamadas: reglas locales + Ollama opcional. | 112 |
| `candidate_capture.py` | Alternative microphone capture backends (sounddevice and PyAudio) and resampling. | 233 |
| `candidate_listener.py` | Captura y transcripción local de la voz del candidato. | 283 |
| `coach_runtime.py` | Presupuestos de tiempo, cooldowns, rotación de errores y warmup del coach. | 289 |
| `deepseek_provider.py` | DeepSeek Flash: proveedor de texto sin thinking. | 107 |
| `elliptical_prompts.py` | Convierte consignas elípticas del examinador en preguntas completas. | 57 |
| `gemini_keys.py` | Gemini API key pool with rotation on quota exhaustion. | 153 |
| `gemini_transcriber.py` | Batch audio transcription via Gemini (online). | 170 |
| `groq_provider.py` | Groq text generation — the low-latency rung of the provider ladder. | 369 |
| `interview_live.py` | Gemini Live interview coach — realtime system-audio assist facade. | 198 |
| `interview_simulation.py` | Adaptive interviewer simulation facade (re-exports simulation/*). | 70 |
| `keyword_marks.py` | Marcas **clave** del coach: solo para pantalla, nunca para voz ni historial. | 31 |
| `latency_log.py` | Uniform latency instrumentation for every transcription pipeline. | 64 |
| `license_control.py` | Control remoto de licencia (opcional): verificación HMAC independiente de la UI. | 102 |
| `live_transcriber.py` | Fachada de captura de audio y transcripción en vivo (delega a `live_capture/`). | 48 |
| `microphone_test.py` | Microphone diagnostics shared by live and oral-practice workflows. | 366 |
| `notebook_ingest.py` | Ingesta e indexación incremental en SQLite FTS5 de fuentes de NotebookLM. | 147 |
| `notebook_lexical.py` | Búsqueda léxica y armado de fragmentos sobre el índice FTS5 de materias. | 148 |
| `notebooklm_service.py` | Small subprocess adapter for the unofficial NotebookLM CLI. | 249 |
| `notebooklm_sources.py` | Consulta de catálogo y contenido de fuentes vía CLI de NotebookLM. | 46 |
| `nvidia_provider.py` | NVIDIA NIM text generation with API-key rotation. | 329 |
| `onnx_transcriber.py` | Servicio de transcripción offline por lotes con faster-whisper. | 196 |
| `openai_stream.py` | Lectura de respuestas SSE en streaming compatibles con OpenAI. | 28 |
| `oral_style.py` | Reglas y ejemplos de tono oral rioplatense para respuestas del coach. | 25 |
| `provider_chain.py` | Non-Gemini fallback chain (Groq -> NVIDIA), shared by coach and simulator. | 100 |
| `provider_keys.py` | Piezas compartidas por los proveedores de IA: colector de claves, pool con | 209 |
| `question_classifier.py` | Clasificador rápido por LLM para distinguir preguntas de comentarios en examen oral. | 144 |
| `resolver_import.py` | Importación de cuadernos de NotebookLM al índice local SQLite de Resolver. | 36 |
| `resolver_material.py` | Carga y consulta local de material de estudio indexado (SQLite FTS5) para Resolver. | 128 |
| `rust_voice_discovery.py` | Discovery of the local Rust+Vosk binary, Spanish model, and libvosk library. | 166 |
| `rust_voice_engine.py` | Adapter for the local Rust+Vosk streaming voice engine with Gemini Live fallback. | 317 |
| `spoken_metrics.py` | Normalización de términos hablados (F1, métricas, preguntas tras preámbulo) en STT. | 237 |
| `stt_file_adapters.py` | File-mode adapters for the STT engines that normally read a microphone. | 144 |
| `summarizer.py` | Optional online transcript summarization via Google Gemini. | 291 |
| `temario_index.py` | Pick the parts of a long study guide that matter for the current question. | 200 |
| `transcript_chat.py` | Follow-up questions over a finished transcription. | 108 |
| `tts.py` | Natural neural speech with an offline Windows fallback. | 197 |

### python/infrastructure/services/live_interview
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `__init__.py` | Internal modules for the realtime interview/exam coach service. | 1 |
| `coach.py` | Streaming Gemini coach execution with model/key rotation and fallbacks. | 304 |
| `live_transport.py` | Gemini Live websocket transport, reconnection, and audio send/recv loops. | 249 |
| `models.py` | Core data models, exceptions, and mode/language constants for interview_live. | 53 |
| `parsing.py` | Parsing and spoken-text sanitization for coach responses. | 160 |
| `prompts.py` | Prompt templates, oral style rules, intent rules, and context selection. | 289 |
| `providers.py` | Coach provider configuration, client caching, and fallback chain execution. | 246 |
| `question_detection.py` | Audio PCM conversion, STT delta merging, and Spanish oral question detection. | 361 |
| `session.py` | Background asyncio Live session worker, queues, lifecycle, and turn hooks. | 259 |
| `turns.py` | Turn buffering, oral question holding/interpretation, and coach task dispatch. | 290 |

### python/infrastructure/services/simulation
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `__init__.py` | Internal modules for adaptive interview and academic exam simulation. | 1 |
| `parsing.py` | Simulation turn dataclass, JSON truncation recovery, and response parsing. | 140 |
| `providers.py` | Provider budgets, Gemini key-pool retries, and fallback generation for simulations. | 251 |
| `session.py` | State machine and prompt builder for adaptive interview and academic simulations. | 310 |

### python/infrastructure/services/live_capture
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `__init__.py` | Módulos internos de captura de audio y transcripción en tiempo real. | 1 |
| `audio_capture.py` | Loops de captura de sistema/micrófono (soundcard, loopback, sounddevice) y ecualizador. | 253 |
| `constants.py` | Constantes de audio, idiomas, etiquetas y helpers de mezcla PCM mono. | 89 |
| `speech_engines.py` | Motores online/locales Google Speech y Windows System.Speech (PowerShell). | 203 |
| `transcriber.py` | Coordinador `Transcriber`: colas, hilos, grabación WAV/log y sesión live. | 381 |

### python/core/domain
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `__init__.py` | Entidades puras del dominio de AudioText. | 1 |
| `diligencia.py` | Valores puros del informe de diligencia de transcripción (sin I/O). | 96 |
| `entities.py` | Entidad de registro de transcripción persistida en historial. | 15 |

### rust/src (raiz)
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `config.rs` | Carga y guardado de configuración persistente de Resolver (config JSON). | 66 |
| `history.rs` | Persistencia asíncrona en SQLite del historial de turnos y `save_resolver_session` (tabla `transcripciones` + `.txt`). | 219 |
| `main.rs` | Punto de entrada de la app nativa egui y flags CLI (incluido `--test-stop-restart`). | 362 |
| `paths.rs` | Resuelve la carpeta de datos compartida: `AUDITEXT_HOME`, carpeta del ejecutable y carpetas superiores. | 69 |

### rust/src/audio
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `loopback.rs` | Control de pausa/detención y captura WASAPI loopback de audio del sistema. | 234 |
| `mic.rs` | Enumera y captura micrófonos WASAPI; prepara y limpia el WAV de prueba. | 363 |
| `mod.rs` | Módulo de captura, remuestreo y selección de fuentes de audio. | 5 |
| `pcm.rs` | Decodificación de muestras a f32 mono y remuestreo lineal a PCM 16 kHz. | 271 |
| `sources.rs` | Enumeración y selección de dispositivos de entrada y loopback en Windows. | 171 |

### rust/src/stt
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `config.rs` | Descubrimiento de binario STT (`auditext-audio-v2`) y modelo Vosk. | 286 |
| `env.rs` | Descubrimiento de `.env` y construcción del runtime async para el coach. | 71 |
| `material.rs` | Carga de material activo y fuente de audio guardada para la sesión STT. | 74 |
| `mod.rs` | Módulo de reconocimiento de voz local (Vosk) y sesión en vivo. | 12 |
| `pipeline.rs` | Pipeline de procesamiento STT -> detector de turnos -> coach. | 170 |
| `process.rs` | Subproceso `auditext-audio-v2` y lectura de eventos JSONL de Vosk. | 309 |
| `session.rs` | Orquestación de sesión en vivo: audio, STT, detector, coach, TTS e historial. | 361 |
| `synthetic_pcm.rs` | Reproducción de audio PCM sintético desde archivo para pruebas sin micrófono. | 101 |
| `tests.rs` | Pruebas de integración de sesión STT y comandos de la app. | 94 |

### rust/src/detector
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `classifier.rs` | Clasificador de preguntas con Groq para filtrar comentarios del profesor. | 379 |
| `elliptical.rs` | Detección de finales colgantes y expansión de consignas elípticas. | 159 |
| `mod.rs` | Módulo de detección de preguntas y seguimiento de turnos hablados. | 16 |
| `patterns.rs` | Expresiones regulares compiladas para detección y normalización oral. | 217 |
| `rules.rs` | Reglas de extracción, canonicalización e intención de preguntas. | 358 |
| `spoken_metrics.rs` | Normalización de términos hablados (F1, métricas y preguntas tras preámbulo). | 374 |
| `tests.rs` | Pruebas unitarias del detector de preguntas y TurnTracker. | 336 |
| `tracker.rs` | Seguimiento de buffers STT, umbrales de silencio y disparo de turnos. | 310 |

### rust/src/coach
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `chain.rs` | Cadena de proveedores de IA con fallback, reintentos y eventos de turno. | 323 |
| `config.rs` | Configuración de proveedores OpenAI-compatibles (DeepSeek, Groq, NVIDIA). | 150 |
| `history.rs` | Buffer circular de historial reciente de conversación para el coach. | 69 |
| `keys.rs` | Carga de `.env`, sanitización y rotación de pool de claves API. | 190 |
| `mod.rs` | Módulo del coach de IA: proveedores, prompts, streaming y sesión. | 21 |
| `openai_http.rs` | Cliente HTTP streaming para proveedores OpenAI-compatibles. | 347 |
| `parser.rs` | Parseo de respuestas del coach, marcas **clave** y limpieza para voz. | 338 |
| `prompt.rs` | Modos de asistencia, reglas de respuesta y armado de prompts del coach. | 209 |
| `provider.rs` | Trait de proveedor y clasificación de errores transitorios o permanentes. | 218 |
| `session.rs` | Sesión de turnos del coach en Tokio con cancelación y estado. | 141 |
| `sse.rs` | Parser incremental de eventos Server-Sent Events (SSE). | 91 |
| `tests_parity.rs` | Pruebas de paridad de configuración, claves e historial del coach. | 167 |
| `tests_session.rs` | Pruebas de sesión, fallback y cancelación del coach. | 323 |

### rust/src/rag
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `catalog.rs` | Descubrimiento de índices SQLite locales por perfil y selección de materia. | 316 |
| `lexical.rs` | Búsqueda léxica FTS5 y recorte de pasajes relevantes de la materia. | 290 |
| `mod.rs` | Módulo RAG local para resolver contexto de estudio desde SQLite. | 65 |
| `tests.rs` | Pruebas de tokenización, catálogo y recuperación léxica RAG. | 347 |
| `tokenize.rs` | Normalización sin tildes, tokenización y selección de contexto por presupuesto. | 261 |

### rust/src/tts
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `mod.rs` | Controlador de síntesis de voz (TTS) en hilo dedicado con cancelación. | 91 |
| `sapi.rs` | Wrapper sobre Windows SAPI (`ISpeechVoice`) para lectura en voz alta. | 89 |
| `tests.rs` | Pruebas del controlador TTS y cola de lectura. | 96 |

### rust/src/ui
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `app.rs` | Aplicación principal `ResolverApp` (eframe/egui), router `Screen` y ciclo de eventos. | 191 |
| `diagnostics.rs` | Métricas de arranque, latencia de primer frame y diagnóstico headless. | 112 |
| `fonts.rs` | Registro de tipografías semibold/bold en el contexto egui. | 77 |
| `header.rs` | Barra superior de controles: materia, fuente de audio, estado y acciones. | 185 |
| `mod.rs` | Módulo de interfaz gráfica egui de Resolver y shell multipantalla. | 11 |
| `nav.rs` | Barra lateral colapsable (8 entradas) y enrutador `Screen`. | 336 |
| `panels.rs` | Paneles de pregunta, respuesta, transcripción e historial de turnos. | 364 |
| `rich_text.rs` | Renderizado de texto enriquecido con negritas para marcas `**clave**`. | 102 |
| `session_control.rs` | Ciclo de vida de la sesión de Resolver: iniciar tras detener, detener y guardar en Historial + TXT. | 92 |
| `settings.rs` | Pantalla Ajustes: rutas, motor STT, estado de claves sin valores y abrir datos. | 368 |
| `tokens.rs` | Tokens de diseño replicados de `E:/Auditext/DESIGN.md` y `design/tokens.py`. | 143 |

### rust/src/live
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `buffer.rs` | `TranscriptBuffer`: vista acotada a 64 KiB en memoria y volcado completo a archivo spool temporal. | 211 |
| `mod.rs` | Módulo de lógica para la pantalla En vivo (`buffer`, `session`, `storage`). | 5 |
| `session.rs` | Worker de sesión En vivo que reutiliza WASAPI loopback y subproceso Vosk STT. | 306 |
| `storage.rs` | Guardado en tabla `transcripciones` de SQLite y `.txt` opcional en carpeta de grabaciones. | 233 |

### rust/src/ui/live
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `mod.rs` | Estado `LiveScreenState`, cronómetro, manejo de eventos y exclusión de captura con Resolver. | 288 |
| `tests.rs` | Pruebas de Detener: drena eventos pendientes, bloquea el reinicio y espera el cierre del worker. | 82 |
| `view.rs` | Renderizado egui de Transcripción en vivo (barra, fuente de audio, autoscroll y avisos). | 375 |

### rust/src/interview
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `mic.rs` | Dictado por micrófono con Vosk para responder turnos del simulador (`DictationJob`). | 120 |
| `mod.rs` | Preparación de entrevista (`Preparation`): puesto/materia, notas, RAG local y fuente de audio. | 40 |
| `parsing.rs` | Parsing de turnos y pistas del simulador, recuperación de JSON truncado y pruebas de paridad. | 224 |
| `session.rs` | Buffer de transcripción de entrevista/simulacro y guardado en tabla `transcripciones`. | 51 |
| `simulation.rs` | Máquina de estados `SimulationSession`, prompts laboral/académico, reintento y `generate_with_chain`. | 394 |

### rust/src/ui/interview
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `mod.rs` | Estado `InterviewScreen`, drenado de eventos de entrevista en vivo, simulador, dictado y guardado. | 396 |
| `persistence.rs` | Guardado asíncrono de la sesión, reintento y descarte de sesiones sin guardar (`can_start_new_session`, `discard_unsaved`). | 46 |
| `sim_view.rs` | Vista egui del simulador adaptativo (chat, devolución, pista, dictado y reporte final). | 181 |
| `view.rs` | Vista egui de preparación y sesión en vivo de Entrevista (material, fuente de audio y coach). | 170 |

### rust/src/ui/mic_test
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `levels.rs` | RMS, pico, nivel medio, diagnóstico y pruebas con PCM sintético. | 288 |
| `mod.rs` | Estado de la prueba, selector, cancelación al cambiar de pantalla y resultados. | 342 |
| `tests.rs` | Pruebas del watchdog de 90 s que cancela la prueba trabada y vuelve a Idle. | 33 |
| `view.rs` | Controles, medidor y transcripción con los tokens compartidos de egui. | 345 |
| `worker.rs` | Captura/replay, eventos de nivel, Vosk y preferencia de micrófono. | 386 |

### rust/src/ui/history_screen
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `detail.rs` | Panel de detalle, acciones de copia, exportación y confirmación de borrado. | 369 |
| `list.rs` | Columna izquierda de Historial: búsqueda, lista paginada de tarjetas y controles de página. | 216 |
| `mod.rs` | Pantalla Historial: listado paginado, búsqueda en hilo aparte, detalle, borrado y exportación. | 376 |
| `store.rs` | Consultas paginadas (50/página), búsqueda y borrado sobre `transcripciones` en SQLite. | 349 |
| `tests.rs` | Pruebas de paginado, búsqueda, detalle y borrado sobre el esquema SQLite de Python. | 165 |
| `worker.rs` | Hilo dedicado para consultas SQLite, borrado y exportación sin bloquear la UI. | 206 |

### rust/src/export
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `docx_writer.rs` | Escritura de documentos DOCX compatibles con `python-docx` mediante `docx-rs`. | 35 |
| `mod.rs` | Exportación de transcripciones a TXT, SRT, VTT y DOCX con diálogo nativo Windows. | 247 |
| `tests.rs` | Pruebas unitarias y de paridad byte a byte/párrafos DOCX contra fixtures de Python. | 153 |

### rust/src/diligence
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `metadata.rs` | Escaneo de carpetas `B-*`, lectura de sidecars `.txt` (UTF-8/Windows-1252) y orden cronológico. | 99 |
| `mod.rs` | Tipos de dominio de Diligencia (`Outcome`, `Header`, `Turn`, `Event`) y helpers de texto. | 80 |
| `parity.rs` | Runner `--diligence-parity` para validar DOCX, reglas de clasificación y timeout de Ollama. | 143 |
| `report.rs` | Generación del informe Word de diligencia en formato A4 mediante `docx_writer`. | 96 |
| `rules.rs` | Reglas locales de clasificación (Negativo/Revisar/Transcribir) y cliente Ollama con timeout de 2 s. | 127 |
| `tests.rs` | Pruebas unitarias de metadata, reglas, exportación DOCX y timeout de Ollama con servidor local. | 206 |

### rust/src/ui/diligence
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `dialog.rs` | Diálogo nativo Windows (`IFileOpenDialog`) en hilo COM propio para elegir carpeta `B-*`. | 29 |
| `mod.rs` | Estado `DiligenceScreen`, cola Whisper `FilesWorker`, sugerencias en hilo aparte y exportación. | 234 |
| `view.rs` | Renderizado egui de Diligencia: barra superior, cabecera, lista de eventos y detalle de turnos. | 278 |

### rust/src/notebook_import
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `mod.rs` | Tipos de la importación y orquestación `import_notebook`. | 188 |
| `cli.rs` | `NlmClient`: corre el CLI `nlm` sin consola, con timeouts, perfil y cancelación. | 393 |
| `ingest.rs` | Índice FTS5 con el formato de Python: fragmentos de 900/160, ingesta incremental y `catalog.sqlite3`. | 364 |
| `runner.rs` | Modo headless `--list-notebooks` / `--import-notebook`. | 80 |
| `tests.rs` | Fragmentado, parseo, ingesta incremental y paridad con el índice de Python. | 377 |

### rust/src/ui/notebook_import
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `mod.rs` | Estado del diálogo, worker en hilo aparte, progreso, cancelación y recarga de materias. | 308 |
| `view.rs` | Ventana egui: cuenta, cuaderno, materia, refresco y progreso. | 238 |

### rust/src/domain
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `events.rs` | Canales y eventos entre worker de sesión, TTS y UI (`UiEvent`, `AppCommand`). | 70 |
| `mod.rs` | Módulo de tipos de dominio, turnos, eventos y datos demo. | 5 |
| `sample.rs` | Turno de ejemplo y streamer demo para pruebas visuales sin audio real. | 124 |
| `turn.rs` | Modelo de turno, estado de sesión y estado principal `ResolverState`. | 377 |

### rust/src/history
| Archivo | Qué hace | Líneas |
| --- | --- | ---: |
| `tests.rs` | Pruebas de persistencia, carga y esquema compartido contra `rust/tests/fixtures/python_schema.sql`. | 184 |

## 3. Si falla X, mirá acá

| Problema | En Python (ruta y función principal) | En Rust `resolver-rs` (ruta y función principal) |
| --- | --- | --- |
| **No detecta una pregunta / toma un comentario como pregunta** | `python/infrastructure/services/spoken_metrics.py` (`normalize_spoken_ml_question`, `permissive_exam_prompt`, `recover_f1_question`), `python/infrastructure/services/live_interview/question_detection.py` (`interpret_question_candidate`, `extract_question_candidate`) y `python/infrastructure/services/question_classifier.py` | `rust/src/detector/rules.rs` (`interpret_question_candidate`, `extract_question_candidate`), `rust/src/detector/spoken_metrics.rs` (`normalize_spoken_ml_question`, `permissive_exam_prompt`), `rust/src/detector/classifier.rs` y `tracker.rs` |
| **Respuesta lenta o vacía** | `python/infrastructure/services/live_interview/coach.py` (`coach_assist`, `_stream_coach`), `python/infrastructure/services/live_interview/providers.py`, `python/infrastructure/services/provider_chain.py` (`generate_with_fallback`) y `python/infrastructure/services/coach_runtime.py` (`bounded_turn`, `provider_call`) | `rust/src/coach/chain.rs` (`ProviderChain::stream_turn`), `rust/src/coach/openai_http.rs` (`OpenAiProvider`), `rust/src/coach/session.rs` (`CoachSession`) |
| **No escucha audio o no puedo elegir la fuente** | `python/presentation/views/interview/audio_sources.py` (`AudioSourcesController.refresh_devices`, `refresh_audio_sources`), `python/presentation/views/live/session.py` (`refresh_sources`) e `python/infrastructure/audio/process_loopback.py` | `rust/src/audio/sources.rs` (`AudioPicker`, `AudioChoices`), `rust/src/audio/loopback.rs` (`AudioControl`, `spawn`) |
| **Vosk / transcripción** | `python/infrastructure/services/rust_voice_engine.py` (`discover_rust_voice_config`, `RustVoiceProcess`, `run_rust_session`), `python/infrastructure/services/live_transcriber.py` y `python/infrastructure/services/onnx_transcriber.py` | `rust/src/stt/config.rs` (`discover_stt_config`), `rust/src/stt/process.rs` (`SttProcess::spawn`), `rust/src/stt/pipeline.rs` (`handle_turn_action`, `dispatch_detected_turn`) y `rust/src/stt/session.rs` (`spawn_live_session`) |
| **Material de la materia** | `python/infrastructure/services/resolver_material.py` (`ResolverMaterial`, `local_subjects`, `index_path`), `python/infrastructure/services/temario_index.py`, `python/infrastructure/services/notebook_lexical.py` y `python/presentation/views/interview/notebook_controller.py` | `rust/src/rag/catalog.rs` (`local_subjects`, `index_path`), `rust/src/rag/lexical.rs` (`retrieve_lexical`), `rust/src/rag/mod.rs` (`resolve_prompt_context`) |
| **Tono de la respuesta** | `python/infrastructure/services/oral_style.py` (`SPANISH_ORAL_STYLE`, `SPANISH_ORAL_STUDENT_STYLE`) e `python/infrastructure/services/live_interview/prompts.py` (`build_coach_prompt`, `intent_rule`) | `rust/src/coach/prompt.rs` (`AssistMode::role_instructions`, `response_rules`) y plantillas en `rust/src/coach/prompts/` (`spanish_oral_style.txt`, `spanish_oral_student_style.txt`, `mode_resolver.txt`) |
| **Se traba la UI (colas / hilos)** | `python/presentation/views/interview/live_presenter.py` (`LivePresenter.drain_queues`, `append_batch`), `python/presentation/views/live/session.py` (`drain_queues`) e `python/infrastructure/services/live_interview/session.py` | `rust/src/ui/app.rs` (`ResolverApp::drain_events`, `ResolverApp::update`) y `rust/src/domain/events.rs` (`event_channel`, `command_channel`) |
| **Historial** | `python/presentation/views/interview/session_persistence.py` (`register_in_history`, `save_session`), `python/presentation/views/interview/history_panel.py`, `python/presentation/views/historial/` e `python/infrastructure/repositories/sqlite_repository.py` | `rust/src/history.rs` (`HistoryWriter`, `load`, `database_path`), `rust/src/ui/history_screen/` (`store.rs`, `worker.rs`, `mod.rs`) y `rust/src/export/mod.rs` |
| **Voz Escuchar (TTS)** | `python/infrastructure/services/tts.py` (`speak_async`, `stop`, `_speak_neural`, `_speak_sapi`) y `python/presentation/views/interview/live_presenter.py` (`speak_reply`) | `rust/src/tts/mod.rs` (`TtsController::speak`, `TtsController::stop`) y `rust/src/tts/sapi.rs` |

## 4. Logs y pruebas

### Dónde están los logs

- **Log de errores principal:** `logs/errores.log` (configurado en `python/config.py`, `error_only_file`).
- **Logs de latencia STT:** generados por `python/infrastructure/services/latency_log.py` en el directorio `logs/`.

### Cómo correr los tests

- **Suite Python (con índice de Resolver aislado en un directorio temporal):**
  ```bash
  AUDITEXT_RESOLVER_INDEX_DIR=/tmp/resolver-empty E:/Auditext/.venv/Scripts/python.exe -m pytest -q
  ```
  En Git Bash / Windows también podés usar un directorio temporal bajo `$TMPDIR` para evitar leer índices locales de `.cache/resolver-fts/`.
- **Test focalizado de Python (1 archivo):**
  ```bash
  E:/Auditext/.venv/Scripts/python.exe -m pytest -q python/tests/test_spoken_metrics.py
  ```
- **Suite Rust (desde `rust/`, en Bash):**
  ```bash
  cd rust && AUDITEXT_HOME=E:/Auditext cargo test --locked
  ```
