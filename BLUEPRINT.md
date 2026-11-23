# Project Blueprint

## Estado actual

Aplicación de escritorio offline-first para transcripción de audio con faster-whisper. En `dev` está mergeado PR #10 (AUD-1..AUD-5: historial Q&A, perfiles NotebookLM, tolerancia a caída del coach, corrección del flujo Live y fuentes de audio). Se recreó `.venv` con CPython 3.11.17 y se instalaron las dependencias. Suite: 514 passed y 226 subtests passed; cinco warnings no bloqueantes. El único primer intento falló porque requirements.txt no incluye pytest; se instaló en el venv para ejecutar la suite.

## Archivos clave

- `.vscode/settings.json`
- `CLAUDE.md`
- `docs/DECISIONS.md`
- `infrastructure/audio/process_loopback.py`
- `infrastructure/repositories/sqlite_repository.py`
- `infrastructure/services/groq_provider.py`
- `infrastructure/services/interview_live.py`
- `infrastructure/services/interview_simulation.py`
- `infrastructure/services/microphone_test.py`
- `infrastructure/services/notebooklm_service.py`
- `infrastructure/services/nvidia_provider.py`
- `infrastructure/services/provider_chain.py`
- `infrastructure/services/summarizer.py`
- `infrastructure/services/tts.py`
- `presentation/views/interview_frame.py`
- `presentation/views/loading.py`
- `presentation/views/microphone_test_frame.py`
- `tests/conftest.py`
- `tests/test_coach_outage.py`
- `tests/test_groq_provider.py`
- `tests/test_interview_live_session_resume.py`
- `tests/test_interview_simulation.py`
- `tests/test_loading_indicator.py`
- `tests/test_microphone_test_frame.py`
- `tests/test_microphone_test_service.py`
- `tests/test_notebook_profile_guards.py`
- `tests/test_notebooklm_service.py`
- `tests/test_process_loopback_sources.py`
- `tests/test_provider_chain.py`
- `tests/test_repository.py`
- `tests/test_simulation_flow.py`
- `tests/test_simulation_retry_buttons.py`
- `tests/test_summarizer.py`
- `tests/test_tts_stop.py`
## Cambios recientes

- 2026-11-23: unificación de auditext-lite. Vista «Diligencia» (`presentation/views/diligencia_frame.py`, controlador `presentation/controllers/diligencia.py`, dominio `core/domain/diligencia.py`, `infrastructure/diligencia/{parser,report_docx}.py`), sugerencias reglas+Ollama (`infrastructure/services/call_analysis.py`), `infrastructure/audio/{telephone_preprocess,segment_playback}.py`, licencia remota opcional (`infrastructure/services/license_control.py`, `presentation/license_gate.py`). Todo con carga perezosa. 16 tests de entrevista fallaban ya antes (test_interview_answer_lang, test_interview_intent_rule).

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
