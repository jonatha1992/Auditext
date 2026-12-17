# Latencia de Entrevista — Auditext

Medición ejecutada el 29/10/2026 en `dev`. Benchmark con la misma pregunta y prompt breve; 5 invocaciones por modelo. TTFT = primera respuesta visible; en proveedores síncronos no hubo streaming, así que TTFT coincide con la respuesta completa. Se mide el tramo de generación con red, no la sesión de audio completa ni un turno real cronometrado de punta a punta.

## Flujo actual
1. `presentation/views/interview_frame.py`: al iniciar Entrevista obtiene selección de fuente loopback (audio del sistema o proceso) y micrófono; inicia `Transcriber` con idioma/contexto/colas y `CandidateListener` para la voz del usuario. Loopback transporta el audio del entrevistador a Gemini Live; el micrófono del candidato se captura/transcribe en paralelo localmente.
2. `infrastructure/services/interview_live.py`: emite audio PCM 16 kHz a `gemini-3.1-flash-live-preview`, recibe/transcripción incremental, acumula turnos. Watchdog detecta fin de pregunta con umbrales 0,65 s (pregunta completa), 1,2 s (accionable) o hasta 4 s (ambigua), sondeado cada 100 ms. `flush_wait` registra ese silencio efectivo.
3. Valida/interpreta la pregunta (confianza mínima 0,82), la agrega al historial y ejecuta el coach. El coach usa Gemini streaming, `thinking_budget=0` cuando aplica, 240 tokens por defecto; emite la primera línea mientras crece para mostrarla antes de completar respuesta.
4. Si Gemini falla/quota/agotamiento, `interview_live.py` pasa a `provider_chain.py`: Groq primero y NVIDIA después. `groq_provider.py`, `nvidia_provider.py` hacen llamadas de generación no-streaming con reintentos/modelos configurados; la cadena es secuencial. Finalmente se publican parciales/respuesta en cola.
5. `presentation/views/interview_frame.py` drena las colas de UI cada 100 ms (`_drain_queues`) y aplica los parciales/respuestas. Incluye espera adicional de hasta un tick para pintar.

## Mediciones reales
| Proveedor/modelo | TTFT min/mediana/máx (ms) | Completa min/mediana/máx (ms) | n |
|---|---:|---:|---:|
| Gemini coach `gemini-3.1-flash-lite` | 778 / 944 / 1377 | 1236 / 1357 / 1749 | 5 |
| Groq `gpt-oss-120b` | 779 / 818 / 830 | 779 / 818 / 830 | 5 |
| Groq `gpt-oss-20b` | 564 / 799 / 1497 | 564 / 799 / 1497 | 5 |
| NVIDIA `nemotron-3.5-lightning-30b-a3b` | 1896 / 1955 / 5770 | 1896 / 1955 / 5770 | 5 |

Estas llamadas se hicieron contra las claves detectadas (sin imprimir valores). El harness temporal está en `C:\Users\jonat\AppData\Local\hermes\cache\scratch\measure_auditext_latency.py`. Smoke `tests/smoke_live_connect.py`: coach OK y conexión `gemini-3.1-flash-live-preview` OK. Pruebas: **132 passed, 81 subtests passed**, 1 warning deprecation.

**Comparación PRD:** el objetivo es mostrar respuesta en ≤4 s desde el cierre de pregunta (`docs/PRD.md:271`). El coach Gemini medido deja margen nominal; NVIDIA mediana cumple pero su máximo 5,77 s no. No medimos extremo a extremo con audio real, por lo que no se puede afirmar cumplimiento integral: se suman endpointing, eventual transcripción, despacho y pintura de UI. El cierre puede añadir hasta 4 s para texto ambiguo; esto solo ya excede el objetivo.

## Cuellos de botella y opciones
- Endpointing es el mayor componente controlable: ventana de 4 s en preguntas ambiguas; aunque completa/accionable baja a 0,65/1,2 s, el ciclo real de escucha incluye ese silencio. Instrumentar `flush_wait`, medir p50/p95 por ruta y ajustar umbrales con precisión de corte.
- Streaming solo en Gemini: TTFT del fallback equivale al fin de la llamada; Groq/NVIDIA no pintan tokens progresivamente. Errores/reintentos y proveedores agotados se recorren secuencialmente. Los presupuestos de fallback pueden alargar fallos (la cadena reserva hasta 12 s por proveedor).
- UI consulta cada 100 ms; pequeño coste (hasta ~100 ms). Gemini usa límite 240 tokens (long-form 700); respuestas mayores aumentan el tiempo completo, no necesariamente TTFT.
- Gemini Live ya transporta audio/transcripción en socket persistente, pero el coach texto es una segunda llamada al modelo. Probar responder nativamente con audio/transcripción del Live puede eliminar llamada/cambio de contexto; configurar endpointing (guía Google sugiere ~500–800 ms para balancear pausas/latencia).
- Deepgram Nova-3 streaming: transcripción parcial/endpointer sobre WebSocket; típico sub-300 ms publicado por terceros, precio oficial $0,0077/min monolingüe y $0,0092/min multilingüe (PAYG; revisar crédito de alta vigente). Podría reducir/estabilizar STT y fin de turno, pero no sustituye el coach.
- Groq streaming: alternativa de bajo TTFT; medición local 20B mediana 799 ms y 120B 818 ms (no-stream completo). Tarifas indicativas: 20B $0,075/$0,30 y 120B $0,15/$0,60 por millón de tokens entrada/salida; hay tier gratuito sujeto a límites. Validar pricing/límites oficiales antes de desplegar.
- OpenAI Realtime speech-to-speech: un WebSocket y VAD semántico pueden evitar cascada; referencias de mercado reportan ~300–800 ms, no medidos aquí. Pricing oficial por tokens de audio (Realtime-2: $32/M entrada, $64/M salida; cached $0,40/M entrada); no es gratis.
- Cartesia Sonic: TTS streaming solo aporta si se decide hablar respuestas; claims de primer audio <90 ms, plan gratuito 20K créditos/mes y plan Pro desde $5/mes según referencias de pricing. No acelera texto visible ni generación LLM.
- faster-whisper local: puede quitar red/costo y preservar privacidad, pero no da endpointing gratis; benchmarks externos varían mucho por hardware/idioma. No se midió en este equipo y el STT actual de micrófono ya es local.

## Mejoras priorizadas (ganancia estimada; validar con E2E)
1. Reducir ventana ambigua de 4 s y separar VAD/silencio de reconocimiento de pregunta; objetivo de cierre p95 ≤1,0–1,2 s: **hasta 2,8–3 s** en ruta lenta, con riesgo de cortes.
2. Usar Groq 20B como primer fallback y habilitar streaming incremental real con render de parciales: **~0,2–0,8 s** percibidos frente a esperar respuesta completa; medida actual 0,56–1,50 s completa.
3. Acotar reintentos/timeout por proveedor y fallar rápido ante quota/agotamiento; excluir proveedor ya agotado de la sesión: **1–12 s** en fallo de proveedor (depende del timeout evitado).
4. Instrumentar timestamps únicos desde último audio/VAD hasta primer píxel y p50/p95 por etapa/dispositivo; ajustar polling UI de 100 a 50 ms si importa: **≤50 ms**.
5. A/B Gemini Live nativo (voz a texto/respuesta) frente a Live + coach HTTP, y Deepgram como STT alternativo: potencial **0,3–1,5 s**, no comprobado; medir calidad/costo antes de cambiar.

## Fuentes y límites
Código y pruebas locales mencionados arriba; PRD línea 271; pricing oficial consultable: [Google Live](https://ai.google.dev/gemini-api/docs/live), [Deepgram](https://deepgram.com/pricing), [OpenAI](https://openai.com/api/pricing), [Groq modelos](https://console.groq.com/docs/models), [Cartesia](https://cartesia.ai/pricing). Cifras de latencia de alternativas son referencias de proveedor/terceros, no mediciones en Auditext; verificarlas al momento de decidir. No se modificó código de la app ni se hizo commit.
