# Decisiones — Auditext

Registro de decisiones del repo (se actualiza en cada `promote-to-test`).

Formato por entrada: `## YYYY-MM-DD — título` con Contexto, Decisión, Alternativas descartadas, Motivo, Impacto, Ticket/commit.

---

## 2026-11-23 — Unificación de auditext-lite en Auditext

- **Contexto**: había dos apps de escritorio de transcripción (Auditext y auditext-lite). Se decide mantener una sola.
- **Decisión**: se portan a Auditext las funciones exclusivas de lite: modo Diligencia (sidecars B-*, clasificación, turnos A/B, Word de diligencia), sugerencias por reglas + Ollama opcional, limpieza de audio telefónico, reproducción de turnos recortados en cámara lenta y control remoto de licencia opcional. Lo equivalente (historial SQLite, modelos small/medium/large-v3, exportación Word de transcripciones, build PyInstaller) no se duplicó.
- **Alternativas descartadas**: copiar el paquete `auditext_lite` como subpaquete (duplicaba transcriptor, historial y config); reescribir el historial de lite sobre el repositorio de Auditext (ya existe equivalente).
- **Motivo**: un solo producto y una sola base de código; reutilizar `OfflineTranscriptionService`, `config.repository` y python-docx.
- **Impacto**: nueva vista «Diligencia» creada de forma perezosa; Ollama (`localhost:11434`, timeout 2 s) y los modelos Whisper no se tocan al arrancar. Sin `CONTROL_SIGNING_SECRET` el control de licencia no hace nada. El `appId` de licencia es el de lite (mismo registro en el servidor de control).
