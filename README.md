# AudioText — Transcripción de Escritorio (Offline)

**AudioText** es una aplicación de escritorio para transcripción de audio
totalmente offline usando [faster-whisper](https://github.com/SYSTRAN/faster-whisper).
Incluye modo de captura en vivo (loopback), historial local, resumen con Gemini
(opcional, online) y modo entrevista con IA.

> Consulta el [PRD del producto](docs/PRD.md) y la
> [decisión de separar Entrevista de En vivo](docs/decisions/001-separate-interview-experience.md).

## 🚀 Características

- ✅ **Transcripción offline** con Whisper modelo `small` en CPU (int8)
- ✅ **Captura en vivo** de audio del sistema (loopback WASAPI)
- ✅ **Módulo Entrevista** con captura separada del entrevistador y tu micrófono, contexto conversacional y coach de fluidez
- ✅ **Resolver y examen oral** con interpretación de preguntas incompletas, consignas sin signos y errores habituales del reconocimiento de voz
- ✅ **Resumen opcional** con Gemini (online, bajo demanda)
- ✅ **Diligencia de transcripción**: audios B-* con sidecar TXT, clasificación, sugerencias por reglas (Ollama local opcional), turnos A/B editables, reproducción lenta y Word A4
- ✅ **Historial local** en SQLite con búsqueda y exportación
- ✅ **Reproductor** de audio incorporado
- ✅ **Mejoramiento de audio** (reducción de ruido, VAD, filtros)
- ✅ **Ajuste de idioma** con detección automática y lockeo

## 📦 Requisitos

- **Windows** (loopback WASAPI requiere Windows 10+)
- **Python 3.11+**
- **FFmpeg** incluido en `ffmpeg/bin/`

## 🔧 Instalación

```bash
git clone https://github.com/jonatha1992/AudioText.git
cd AudioText
python -m venv .venv
.venv\Scripts\activate
pip install -r python/requirements.txt
python python/main.py
```

### Gemini (opcional)

Para usar resumen o modo entrevista, creá `.env` en la raíz:

```
GEMINI_API_KEY1=<tu-api-key>
GEMINI_MODEL=gemini-flash-latest
```

`gemini-2.5-flash` ya no sirve: responde 404 "no longer available" con cualquier
key. El pool lo filtra vía `RETIRED_MODELS`.

## Asistencia oral

El sistema conserva la transcripción original y reconstruye únicamente preguntas
con intención académica suficiente. Reconoce preguntas directas, órdenes como
`diferenciame` o `explicá`, y formas abreviadas como `comparación entre X e Y`.

Flujo visible:

1. La pregunta detectada o interpretada aparece arriba de la respuesta.
2. La respuesta anterior se limpia y se muestra un indicador de generación.
3. Si el proveedor devuelve una respuesta vacía, se realiza un solo reintento.
4. Si la transcripción continúa siendo ambigua, se espera otro fragmento en lugar de inventar contenido.

La espera para cerrar una intervención es adaptativa: aproximadamente 0,65 segundos
para una pregunta terminada, 1,2 segundos para una consigna clara sin puntuación y
hasta 4 segundos para texto ambiguo. Se pueden unir hasta dos fragmentos recientes
durante 7 segundos.

Al pausar se bloquea el ingreso de audio y se descartan fragmentos incompletos. Al
reanudar comienza un turno limpio; una pregunta anterior no se mezcla con la nueva.

### Modos académicos

| Modo | Quién pregunta | Función del sistema |
|---|---|---|
| Práctica oral (módulo independiente) | La IA | Formula una pregunta del temario, muestra tu respuesta transcripta, ofrece una pista y decide si repregunta o cambia de tema. |
| Examen oral | Un profesor real | Escucha la pregunta externa y muestra una respuesta breve para que la diga el estudiante. |

En la práctica oral, cada respuesta queda delimitada por **Voy con mi respuesta** y
**Terminé mi respuesta**. El micrófono sólo transcribe entre esas dos acciones: al
comenzar limpia cualquier resto del turno anterior y una pausa natural no se interpreta
como final. Las preguntas se muestran y se leen automáticamente con el micrófono pausado.
Si el estudiante no conoce el concepto, **No lo sé · explicame** solicita una
explicación, una respuesta de ejemplo y una repregunta más simple para comprobar que
lo entendió. Las respuestas incorrectas reciben la misma devolución educativa.
Si pasan 10 segundos sin respuesta, un modal pregunta si quiere seguir pensando o
recibir la explicación. La devolución y el ejemplo se leen en voz alta; la pregunta
siguiente permanece bloqueada hasta pulsar **Siguiente pregunta**.
NotebookLM aparece como fuente principal: conectá la cuenta, elegí una materia y las
preguntas del profesor IA se generan usando el material sincronizado de esa materia.
El botón **Leer pregunta** permite repetirla; pausa el micrófono mientras habla la voz y
lo reanuda al terminar.
El capturador prueba primero la frecuencia nativa del dispositivo y adapta el audio al
formato del reconocimiento, lo que mejora la compatibilidad con micrófonos USB.

## 📁 Estructura

```
AudioText/
├── python/                     # App Python: main.py, config.py, paquetes, tests y AudioText.spec
├── rust/                       # App nativa Rust (Resolver, En vivo, Historial, Archivos, etc.)
├── design/                     # Tokens compartidos y referencias visuales
├── docs/                       # Mapa del código, decisiones y notas
├── logs/                       # Bitácora de errores y auditoría Rust
├── .vscode/                    # Lanzadores F5 y tareas para ambos lenguajes
├── .env.example                # Plantilla de configuración
├── data/, Audios/, ffmpeg/     # Recursos locales compartidos
└── auditext.db, .env, .cache/  # Datos compartidos: historial, claves, índices, modelos
```

Rust resuelve las rutas de datos en `rust/src/paths.rs`, en este orden: `AUDITEXT_HOME`, carpeta del ejecutable y carpetas superiores. Python lo hace en `python/core/paths.py`. VS Code se abre en la raíz: F5 tiene **Iniciar Auditext** (Python) y **Resolver Rust**.

## 🛠️ Desarrollo

```bash
# Headless smoke test
PYTHONPATH=python .venv\Scripts\python.exe -c "import tkinter as tk; from presentation.views.interfaz import crear_interfaz; r=tk.Tk(); crear_interfaz(r); r.update(); print('OK'); r.destroy()"

# Tests
.venv\Scripts\python.exe -m pytest python/tests/

# Smoke test Gemini Live
.venv\Scripts\python.exe python\tests\smoke_live_connect.py

# Tests y build Python desde la raíz
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m PyInstaller --workpath build --distpath dist/windows python/AudioText.spec

# Rust
cd rust
cargo test --locked
cargo clippy --all-targets -- -D warnings
```

## 🦀 App Rust (en migración)

La app nativa Rust convive con la de Python sobre la misma base `auditext.db` y los mismos índices. Resolver ya tiene **Detener → Iniciar** (`rust/src/ui/session_control.rs`), botón **Guardar** que escribe en `transcripciones` y en `.txt` (`rust/src/history.rs`), barra lateral que se colapsa por debajo de 860 pt (`rust/src/ui/nav.rs`) y el flag de prueba `--test-stop-restart`.

La auditoría de paridad contra Python está en `logs/AUDITORIA-RUST.md`: 51 hallazgos, 5 graves arreglados (Historial ya no borra el audio, En vivo vacía los eventos antes de detener, Entrevista con Reintentar/Descartar, Importar NotebookLM se destraba solo, Probar micrófono corta a los 90 s) y 46 pendientes. `cargo test`: 123 tests; clippy 0.

Pendiente de interfaz: microinteracciones (spinner de carga, avisos tipo toast, animaciones cortas). Python tiene toasts y Rust no; Claude define el diseño antes de implementarlo. Fase 8: una pantalla de Python se retira solo cuando Jonatan la probó en Rust.

## 📄 Licencia

Desarrollado por **Correa Jonathan** © 2025.
