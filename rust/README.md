# Auditext Rust

Aplicación nativa de escritorio para Windows: Resolver, transcripción en vivo y por archivos, historial, entrevista y diligencias. Comparte `auditext.db`, `.env`, `.cache/`, modelos, `data/` e índices en la raíz del repo con la app de `../python/`, pero se compila por separado. El crate y el ejecutable se siguen llamando `resolver-rs`.

Desde esta carpeta, en PowerShell con Rust GNU, MinGW, CMake y LLVM disponibles (ver `.cargo/config.toml`):

```powershell
cargo test --locked
cargo build --release --locked
.\target\release\resolver-rs.exe
```

En VS Code, abrí la raíz del repo y usá F5 con **Iniciar Auditext** (Python) o **Resolver Rust**; también está **Tests Rust**. `rust/src/paths.rs` resuelve los datos en este orden: `AUDITEXT_HOME`, carpeta del ejecutable y carpetas superiores. Los overrides por recurso, como `AUDITEXT_DB`, siguen vigentes. La prueba de paridad con Python usa el intérprete de `.venv/` en la raíz compartida y los módulos de `python/` del checkout.

## Estado actual

- Resolver: **Detener → Iniciar** funciona (`rust/src/ui/session_control.rs`); el botón **Guardar** guarda la sesión en la tabla `transcripciones` y en `.txt` (`rust/src/history.rs`); la barra lateral se colapsa por debajo de 860 pt (`rust/src/ui/nav.rs`). Flag de prueba: `--test-stop-restart`.
- Auditoría de paridad contra Python en `../logs/AUDITORIA-RUST.md`: 51 hallazgos, 5 graves arreglados (Historial ya no borra el audio, En vivo vacía los eventos antes de detener, Entrevista con Reintentar/Descartar, Importar NotebookLM se destraba solo, Probar micrófono corta a los 90 s) y 46 pendientes. `cargo test --locked`: 123 tests; clippy 0.
- Pendiente de interfaz: microinteracciones (spinner de carga, avisos tipo toast, animaciones cortas). Python tiene toasts y Rust no; el diseño lo hace Claude antes de implementarlo.
- Fase 8 (retirar Python): una pantalla se retira solo cuando Jonatan la probó en Rust.

Desde la raíz del repo, generá `dist/windows/Resolver` con `powershell.exe -NoProfile -ExecutionPolicy Bypass -File rust/scripts/package_resolver.ps1`. Incluye los modelos y el motor de voz, pero no copia `.env`, la base de datos ni los índices privados.
