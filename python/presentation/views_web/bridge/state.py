"""Constants, clipboard, device listing, and JSON snapshot builders for InterviewBridge."""

from __future__ import annotations

import sys
import time

from config import logger
from infrastructure.services.live_transcriber import WHOLE_SYSTEM_LABEL

# Modos de la entrevista en vivo. ``simulacro`` queda *listado* (aparece en el
# desplegable) pero ``start_session`` lo rechaza: la simulación con IA sigue
# viviendo en InterviewFrame, no en la ventana web.
INTERVIEW_MODES = ("entrevista", "practica", "general")
SIMULATION_MODES = frozenset({"simulacro", "practica_oral"})

# Espejo de interview_frame.MODE_LABELS / LANG_LABELS, sin arrastrar el stack de
# Tk al importar este módulo.
MODE_LABELS = {
    "Entrevista laboral": "entrevista",
    "Práctica de idioma": "practica",
    "Conversación general": "general",
    "Simulacro con IA": "simulacro",
}
LANG_LABELS = {
    "Español": "es",
    "Inglés": "en",
    "El del examinador (automático)": "auto",
}

# Mismas claves de persistencia que interview_frame para no bifurcar settings.
_MODE_SETTING_KEY = "interview_assist_mode"
_LANG_SETTING_KEY = "interview_answer_lang"
_CONTEXT_SETTING_KEY = "interview_context"

_MAX_TURNS = 300


def _copy_to_clipboard(text: str) -> None:
    """Copia al portapapeles del sistema (Windows). No-op fuera de win32."""
    if sys.platform != "win32" or not text:
        return
    try:
        import ctypes

        cf_unicodetext = 13
        gmem_moveable = 0x0002
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        if not user32.OpenClipboard(None):
            return
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(gmem_moveable, (len(text) + 1) * 2)
            if not handle:
                return
            ptr = kernel32.GlobalLock(handle)
            try:
                ctypes.windll.kernel32.lstrcpyW(ptr, text)
            finally:
                kernel32.GlobalUnlock(handle)
            user32.SetClipboardData(cf_unicodetext, handle)
        finally:
            user32.CloseClipboard()
    except Exception:
        logger.debug("No se pudo copiar al portapapeles", exc_info=True)


def list_audio_devices() -> tuple[list[dict], dict, list[dict], dict]:
    sources = [{"label": WHOLE_SYSTEM_LABEL, "value": "loopback", "id": None}]
    source_map = {WHOLE_SYSTEM_LABEL: ("loopback", None)}
    try:
        from infrastructure.audio import process_loopback

        for name, pid in process_loopback.list_audio_apps():
            label = f"💻  App: {name} (PID {pid})"
            sources.append({"label": label, "value": "app", "id": pid})
            source_map[label] = ("app", pid)
    except Exception:
        logger.warning("No se pudo listar las apps con audio", exc_info=True)

    mics: list[dict] = []
    mic_map: dict = {}
    try:
        import soundcard as sc

        for mic in sc.all_microphones():
            label = f"🎤  {mic.name}"
            mics.append({"label": label, "value": mic.name})
            mic_map[label] = mic.name
    except Exception:
        logger.exception("No se pudo listar los micrófonos")

    return sources, source_map, mics, mic_map


def format_elapsed(start_ts: float | None) -> str | None:
    if start_ts is None:
        return None
    secs = int(time.time() - start_ts)
    return f"{secs // 60:02d}:{secs % 60:02d}"


def build_header(bridge) -> dict:
    if bridge._error:
        return {"status": "error", "label": bridge._error}
    if bridge._phase == "preparacion":
        return {"status": "preparando", "label": "Preparación"}
    if bridge._phase == "cerrando":
        return {"status": "finalizada", "label": "Entrevista lista"}
    kind = "escuchando"
    if bridge._paused:
        kind = "pausada"
    elif bridge._status.startswith(
        ("Resolviendo pregunta", "Generando sugerencias", "Conectando")
    ) or (bridge._assist is not None and getattr(bridge._assist, "partial", False)):
        kind = "procesando"
    header = {"status": kind, "label": bridge._status}
    tiempo = format_elapsed(bridge._start_ts)
    if tiempo:
        header["tiempo"] = tiempo
    return header


def build_question_state(bridge) -> dict:
    if bridge._last_question:
        provider = getattr(bridge._assist, "provider", "Gemini") or "Gemini"
        return {"texto": bridge._last_question, "meta": f"Entrevistador · {provider}"}
    return {"texto": "", "meta": ""}


def build_answer_state(bridge) -> dict:
    assist = bridge._assist
    if assist is None:
        return {
            "clave": "",
            "texto": "",
            "streaming": False,
            "ideas": [],
            "frase_puente": "",
        }
    respuestas = assist.respuestas or []
    return {
        "clave": respuestas[0] if len(respuestas) > 0 else "",
        "texto": respuestas[1] if len(respuestas) > 1 else "",
        "streaming": bool(getattr(assist, "partial", False)),
        "ideas": list(assist.ideas_clave or []),
        "frase_puente": assist.frase_puente or "",
    }


def build_resumen(transcript: list[dict]) -> str:
    interviewer = sum(
        len(t["texto"].split()) for t in transcript if t["hablante"] == "entrevistador"
    )
    candidate = sum(
        len(t["texto"].split()) for t in transcript if t["hablante"] == "vos"
    )
    return f"Entrevistador: {interviewer} palabras · Vos: {candidate} palabras."


def build_hint(saved: bool) -> str:
    if saved:
        return "✅  Lista en Historial — abrí la pestaña y tocá ▶ para escuchar."
    return "El audio se está guardando en Historial para que puedas escucharlo."


def build_snapshot(bridge) -> dict:
    state: dict = {"phase": bridge._phase, "header": build_header(bridge)}
    if bridge._phase == "preparacion":
        state["modos"] = [{"label": lbl, "value": val} for lbl, val in MODE_LABELS.items()]
        state["idiomas"] = [{"label": lbl, "value": val} for lbl, val in LANG_LABELS.items()]
        state["contexto"] = bridge._context
    elif bridge._phase == "activo":
        state["pregunta"] = build_question_state(bridge)
        state["respuesta"] = build_answer_state(bridge)
        state["transcripcion"] = [dict(t) for t in bridge._transcript]
        state["fuente"] = bridge._source_label
        state["nivel"] = list(getattr(bridge.worker, "last_bands", []) or [])[:24]
    else:
        state["resumen"] = build_resumen(bridge._transcript)
        state["hint"] = build_hint(bridge._saved)
    return state


def format_conversation_history(transcript: list[dict]) -> str:
    lines = []
    for t in transcript:
        role = "ENTREVISTADOR" if t["hablante"] == "entrevistador" else "CANDIDATO"
        lines.append(f"{role}: {t['texto']}")
    return "\n".join(lines[-12:])


def build_combined_transcript(turns: list[dict], assist) -> str:
    parts = []
    for t in turns:
        if not t["texto"].strip():
            continue
        role = "ENTREVISTADOR" if t["hablante"] == "entrevistador" else "CANDIDATO"
        parts.append(f"{role}\n{t['texto']}")
    text = "\n\n".join(parts).strip()
    if assist is not None:
        respuestas = [r for r in (assist.respuestas or []) if r and r.strip()]
        if respuestas:
            text += "\n\nSUGERENCIAS DEL COACH\n\n" + "\n\n".join(respuestas)
    return text


def new_turn(bridge, role: str) -> dict:
    turn = {
        "hora": time.strftime("%H:%M"),
        "hablante": role,
        "texto": "",
        "en_curso": True,
    }
    bridge._transcript.append(turn)
    if len(bridge._transcript) > _MAX_TURNS:
        del bridge._transcript[: len(bridge._transcript) - _MAX_TURNS]
    return turn


def seal_candidate(bridge) -> None:
    if bridge._candidate_open is not None:
        bridge._candidate_open["en_curso"] = False
        bridge._candidate_open = None


def append_interviewer(bridge, chunk: str) -> None:
    parts = chunk.split("\n")
    for i, part in enumerate(parts):
        if part:
            if bridge._interviewer_open is None:
                bridge._interviewer_open = new_turn(bridge, "entrevistador")
            bridge._interviewer_open["texto"] += part
        if i < len(parts) - 1:
            if bridge._interviewer_open is not None:
                bridge._interviewer_open["en_curso"] = False
                bridge._interviewer_open = None
            seal_candidate(bridge)


def append_candidate(bridge, chunk: str) -> None:
    if bridge._candidate_open is None:
        bridge._candidate_open = new_turn(bridge, "vos")
    bridge._candidate_open["texto"] += chunk
    bridge.worker.add_candidate_turn(chunk)


def drain_once(bridge) -> None:
    with bridge._lock:
        while not bridge.status_queue.empty():
            status = bridge.status_queue.get_nowait()
            bridge._status = status
            if status.startswith("Error") or "error" in status.lower():
                bridge._error = status

        while not bridge.interviewer_queue.empty():
            append_interviewer(bridge, bridge.interviewer_queue.get_nowait())

        while not bridge.candidate_queue.empty():
            append_candidate(bridge, bridge.candidate_queue.get_nowait())

        while not bridge.assist_queue.empty():
            assist = bridge.assist_queue.get_nowait()
            if getattr(assist, "pregunta_es", ""):
                bridge._last_question = assist.pregunta_es
            bridge._assist = assist


def reset_runtime_state(bridge) -> None:
    bridge._assist = None
    bridge._last_question = ""
    bridge._transcript.clear()
    bridge._interviewer_open = None
    bridge._candidate_open = None
