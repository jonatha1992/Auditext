# Plan: pasar Auditext entera a Rust

Decisión (16/12/2026): Auditext pasa a Rust **por partes**. Python sigue siendo la app de uso diario hasta que su pantalla tenga reemplazo en Rust verificado. Cada fase termina con una app que se puede usar.

## Estado actual

- Código Python en `python/` y código Rust en `rust/`. Los datos compartidos quedan en la raíz: `auditext.db`, `.env`, `.cache/`, modelos y `data/`. La carpeta vieja del crate ya no existe; el crate y el ejecutable se siguen llamando `resolver-rs`.
- Rutas de datos: `rust/src/paths.rs` resuelve en orden `AUDITEXT_HOME`, carpeta del ejecutable y carpetas superiores; Python usa `python/core/paths.py`. VS Code F5: **Iniciar Auditext** (Python) y **Resolver Rust**.
- Resolver: **Detener → Iniciar** funciona (`rust/src/ui/session_control.rs`), el botón **Guardar** guarda en `transcripciones` + `.txt` (`rust/src/history.rs`), la barra lateral se colapsa por debajo de 860 pt (`rust/src/ui/nav.rs`) y existe el flag `--test-stop-restart`.
- Fases 0 a 7 implementadas. Auditoría contra Python en `logs/AUDITORIA-RUST.md`: 51 hallazgos, 5 graves arreglados y 46 pendientes. 123 tests; clippy 0.
- Pendiente de interfaz: microinteracciones (spinner de carga, avisos tipo toast, animaciones cortas). Python tiene toasts y Rust no; el diseño lo hace Claude antes de implementarlo.
- Fase 8: una pantalla se retira solo cuando Jonatan la probó en Rust.

## Por qué
Medido en esta PC:

| | Python | Rust (Resolver) |
| --- | --- | --- |
| Apertura | 5,2 s | 0,46 s |
| Memoria | ~107 MB | ~85 MB |
| Cuelgues | se traba (Whisper + polling + hilos) | sin cuelgues en 29 min |

## Reglas
- Una sola app Rust con barra lateral (como Python), carpeta `rust/`.
- Cada pantalla nueva reutiliza lo que ya existe: audio, STT Vosk, `coach/`, `rag/`, `history.rs`, `tts/`.
- Misma base `auditext.db` y mismos índices: Python y Rust conviven sin migrar datos. Una prueba compara el esquema de las tablas compartidas y falla si dejan de coincidir.
- Ningún archivo pasa de 400 líneas, sin código slop. Los tests de paridad comparan con Python antes de borrar nada.
- Una pantalla de Python se retira solo cuando la de Rust pasa sus E2E y Jonatan la probó en Rust.

## Fases (en orden de uso)

| Fase | Pantalla | Qué se reutiliza | Qué es nuevo | Riesgo |
| --- | --- | --- | --- | --- |
| 0 | **Base**: barra lateral + navegación + Ajustes mínimos | UI Resolver, `config.rs` | barra lateral, router de pantallas | bajo |
| 1 | **En vivo** (transcribir lo que suena) | loopback, selector de fuente, Vosk | guardar WAV/TXT de la sesión | bajo |
| 2 | **Historial** (ver, buscar y exportar) | `history.rs`, tabla `transcripciones` | búsqueda con FTS/LIMIT, paginado, exportar TXT/SRT/VTT/DOCX (`docx-rs`) | medio |
| 3 | **Probar micrófono** | captura y Vosk | captura de micrófono, medidor de nivel | bajo |
| 4 | **Archivos** (transcribir MP3/WAV/M4A/FLAC) | historial y exportar | Whisper con `whisper-rs` (whisper.cpp) en lugar de faster-whisper; decodificar con `symphonia` | **alto**: comparar calidad y velocidad contra faster-whisper antes de seguir |
| 5 | **Entrevista y simulador** | `coach/`, `rag/`, detector | turnos del simulador, panel de chat (hoy pywebview) | medio |
| 6 | **Diligencia** (audios B-*, Ollama, informe Word) | Archivos, `docx-rs` | reglas A/B, cliente Ollama | medio |
| 7 | **Importar NotebookLM** | índices FTS5 | se mantiene `notebooklm-mcp-cli` como proceso externo (no tiene equivalente Rust) | medio |
| 8 | **Retiro de Python** | todo | instalador/portable único, borrar pantallas Python reemplazadas | bajo |

## Cómo se trabaja cada fase
1. Analizar la pantalla Python, con su paquete ya separado y `docs/MAPA-CODIGO.md`.
2. Implementar en Rust con hasta 2 agentes en paralelo, cada uno en carpetas propias.
3. Probar: tests de paridad con Python, `cargo test`, clippy en 0, gate en 0 y E2E a 1366×768 y 1024×640 con escala 1/1,25/1,5.
4. Medir apertura y memoria, y anotarlo en `BLUEPRINT.md`.
5. Jonatan la prueba en Rust y da el OK. Recién ahí se retira la pantalla Python.

## Pendientes de Resolver
- Microinteracciones (spinner de carga, avisos tipo toast, animaciones cortas): Python tiene toasts y Rust no; Claude define el diseño antes de implementarlo.
- 46 hallazgos pendientes de `logs/AUDITORIA-RUST.md`.
- Prueba de 60 minutos sin cortes, a correr cuando la PC esté libre.
- Prueba real de Jonatan: «Escuchar desde» y Escuchar por los parlantes.
