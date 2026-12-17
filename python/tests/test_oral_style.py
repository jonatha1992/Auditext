from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from infrastructure.services import interview_live as live
from infrastructure.services import interview_simulation as sim


COACH_REPLY = (
    "R: BFS usa una cola y visita primero los nodos más cercanos al origen. "
    "Va procesando los nodos en el mismo orden en que los descubre.\n"
    "A: Si la búsqueda parte de un nodo con dos vecinos, visita ambos antes de pasar "
    "a los vecinos de cualquiera de ellos.\n"
    "P: ¿Qué estructura usa BFS?\nI: cola; recorrido por niveles\n"
)


@pytest.mark.parametrize("route", ["gemini", "fallback"])
@pytest.mark.parametrize(
    "mode, lang, effective_lang, rule",
    [
        ("resolver", "es", "es", "A: dejala vacía"),
        ("examen_oral", "en", "es", "detalles o un ejemplo concreto"),
        ("prueba_oral", "es", "es", "Ningún ejemplo resuelto"),
        ("entrevista", "es", "es", "apoyadas en su CV/contexto"),
        ("entrevista", "en", "en", "apoyadas en su CV/contexto"),
        ("entrevista", "auto", "auto", "apoyadas en su CV/contexto"),
        ("practica", "es", "es", "las respuestas deben CUMPLIR el ejercicio"),
        ("general", "es", "es", "copiloto de conversación"),
    ],
)
def test_coach_style_reaches_provider(monkeypatch, route, mode, lang, effective_lang, rule):
    stream = Mock(return_value=[SimpleNamespace(text=COACH_REPLY)])
    provider = Mock()
    provider.generate.return_value = COACH_REPLY
    monkeypatch.setattr(live, "COACH_MODELS", ["test-model"])
    monkeypatch.setattr(live, "_broken_models", set())
    monkeypatch.setattr(live, "_COACH_SKIPS_GEMINI", False)
    monkeypatch.setattr(live, "_get_client", lambda *_: SimpleNamespace(models=SimpleNamespace(generate_content_stream=stream)))
    monkeypatch.setattr(live, "_fallback_providers", lambda: [("NVIDIA", provider)])
    monkeypatch.setattr(live.gemini_keys.pool, "available", lambda: ["k"] if route == "gemini" else [])
    monkeypatch.setattr(live.coach_runtime, "unavailable", lambda *_: False)
    monkeypatch.setattr(live.coach_runtime, "model_unavailable", lambda *_: False)
    monkeypatch.setattr(live.coach_runtime, "select_key", lambda _: True)
    monkeypatch.setattr(live.coach_runtime, "provider_call", lambda _, call, on_partial, **kwargs: call(on_partial))
    result = live.coach_assist("BFS usa una cola", "¿Qué estructura usa BFS?", mode=mode, answer_lang=lang)

    if route == "gemini":
        stream.assert_called_once()
        provider.generate.assert_not_called()
        prompt = stream.call_args.kwargs["contents"]
    else:
        provider.generate.assert_called_once()
        stream.assert_not_called()
        prompt = provider.generate.call_args.args[0]
    assert result.pregunta_es == "¿Qué estructura usa BFS?"
    assert rule in prompt
    assert f"R y A {live.ANSWER_LANGS[effective_lang]}." in prompt
    assert "Las líneas P e I van siempre en español." in prompt
    assert "EXACTAMENTE en estas cuatro líneas" in prompt
    assert ("rioplatense sobrio" in prompt) == (effective_lang != "en")
    if effective_lang == "auto":
        assert "Solo para el texto en español: Usá un español rioplatense" in prompt
    if effective_lang != "en":
        assert "estudiante argentino de 4.º año de ingeniería" in prompt
        assert "voseo" in prompt
        assert "sin punto y coma" in prompt
        assert "palabras de todos los días" in prompt
        assert "Ejemplo de tono" in prompt
        assert "nada de 'che', 're', 'boludo'" in prompt
        assert "No cambies el sentido ni inventes hechos o anécdotas." in prompt
    else:
        assert "Ejemplo de tono" not in prompt


def test_coach_fallback_repair_retains_style(monkeypatch):
    provider = Mock()
    provider.generate.side_effect = ["R: Usa una cola.\n", COACH_REPLY]
    monkeypatch.setattr(live.gemini_keys.pool, "available", lambda: [])
    monkeypatch.setattr(live, "_fallback_providers", lambda: [("NVIDIA", provider)])
    monkeypatch.setattr(live.coach_runtime, "unavailable", lambda *_: False)
    monkeypatch.setattr(live.coach_runtime, "remaining", lambda default: default)
    monkeypatch.setattr(live.coach_runtime, "provider_call", lambda _, call, on_partial, **kwargs: call(on_partial))
    result = live.coach_assist("BFS usa una cola", "¿Qué estructura usa BFS?", mode="examen_oral")

    first, repair = [call.args[0] for call in provider.generate.call_args_list]
    assert repair.startswith(first)
    assert "rioplatense sobrio" in repair
    assert "mantener el registro indicado arriba" in repair
    assert len(result.respuestas) == 2


@pytest.mark.parametrize("route", ["gemini", "fallback"])
@pytest.mark.parametrize("lang, language", [("es", "Spanish"), ("en", "English")])
@pytest.mark.parametrize("mode, rubric", [("academic", "evaluate conceptual correctness"), ("interview", "Cover relevant competencies")])
def test_simulation_style_reaches_turns_and_hints(monkeypatch, mode, rubric, lang, language, route):
    replies = [
        '{"action":"next_topic","question":"¿Qué estructura usa BFS?"}',
        '{"hint":"Pensá en el orden de llegada."}',
        '{"action":"finish","question":"","feedback":"Bien explicado.","example_answer":"BFS usa una cola."}',
    ]
    gemini = Mock(side_effect=replies if route == "gemini" else None)
    provider = Mock()
    provider.generate.side_effect = replies
    monkeypatch.setattr(sim, "_generate_with_gemini", gemini)
    monkeypatch.setattr(sim.gemini_keys.pool, "available", lambda: ["k"] if route == "gemini" else [])
    monkeypatch.setattr(sim.provider_chain, "fallback_providers", lambda: [("Groq", provider)])
    session = sim.InterviewSimulationSession("BFS usa una cola", answer_lang=lang, simulation_type=mode)

    assert session.start().question == "¿Qué estructura usa BFS?"
    assert session.hint() == "Pensá en el orden de llegada."
    assert session.submit_answer("Usa una cola").example_answer == "BFS usa una cola."
    chosen, unused = (gemini, provider.generate) if route == "gemini" else (provider.generate, gemini)
    unused.assert_not_called()
    opening, hint, feedback = [call.args[0] for call in chosen.call_args_list]
    for prompt in (opening, feedback):
        assert rubric in prompt
        assert f"question at a time in {language}." in prompt
        assert '"action":"follow_up|next_topic|finish"' in prompt
    assert f"conceptual hint in {language}." in hint
    assert 'Return only valid JSON: {"hint":""}' in hint
    assert "Do not state the answer" in hint
    for prompt in (opening, hint, feedback):
        assert ("rioplatense sobrio" in prompt) == (lang == "es")
        assert "Ejemplo de tono" not in prompt


def test_simulation_json_retry_retains_style():
    generate = Mock(side_effect=["salida inválida", '{"action":"next_topic","question":"¿Qué estructura usa BFS?"}'])
    session = sim.InterviewSimulationSession("BFS usa una cola", generate=generate, simulation_type="academic")

    assert session.start().question == "¿Qué estructura usa BFS?"
    first, retry = [call.args[0] for call in generate.call_args_list]
    assert "rioplatense sobrio" in first
    assert retry.startswith(first)
    assert "ONE compact JSON object" in retry
