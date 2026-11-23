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
pip install -r requirements.txt
python main.py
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
├── main.py                     # Entry point
├── config.py                   # Logging, ffmpeg, DI container
├── requirements.txt            # Dependencias pip
├── AudioText.spec              # PyInstaller spec
├── .env.example                # Template para Gemini keys
│
├── core/                       # Dominio (entidades, interfaces)
├── presentation/               # GUI (views, controllers)
├── infrastructure/             # Implementaciones (servicios, repos, audio)
├── tests/                      # Tests unitarios y smoke
├── hooks/                      # PyInstaller runtime hook
├── icons/                      # Icono de la app
├── data/                       # Audios de sesiones
├── ffmpeg/                     # Binarios FFmpeg
├── Audios/                     # Samples de prueba
└── pretrained_models/          # Modelo speaker recognition
```

## 🛠️ Desarrollo

```bash
# Headless smoke test
.venv\Scripts\python.exe -c "import tkinter as tk; from presentation.views.interfaz import crear_interfaz; r=tk.Tk(); crear_interfaz(r); r.update(); print('OK'); r.destroy()"

# Tests
.venv\Scripts\python.exe -m pytest tests/

# Smoke test Gemini Live
.venv\Scripts\python.exe tests\smoke_live_connect.py

# Build con PyInstaller
.venv\Scripts\pyinstaller AudioText.spec
```

## 📄 Licencia

Desarrollado por **Correa Jonathan** © 2025.
