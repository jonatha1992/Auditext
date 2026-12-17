import asyncio
import json
import threading
from unittest.mock import AsyncMock, Mock

import pytest

from infrastructure.services import interview_live as live
from infrastructure.services.question_classifier import QuestionClassifier


HARD_TURNS = (
    ("el F1 y la precisión son lo mismo", "¿El F1 score y la precisión son lo mismo?"),
    ("entonces overfitting es bueno o malo", "¿El overfitting es bueno o malo?"),
    ("te animo a que me cuentes la diferencia entre precisión y recall", "¿Cuál es la diferencia entre precisión y recall?"),
    ("quiero escuchar tu definición de descenso del gradiente", "¿Qué es el descenso del gradiente?"),
    ("perfecto, ahora me interesa tu criterio para elegir una métrica de clasificación", "¿Qué criterio usarías para elegir una métrica de clasificación?"),
    ("con clases desbalanceadas existe una alternativa mejor que acurasi", "¿Hay una métrica mejor que accuracy con clases desbalanceadas?"),
    ("tu turno para desarrollar los límites de la búsqueda voraz", "¿Cuáles son los límites de la búsqueda voraz?"),
    ("a ver si podés justificar la elección del umbral de clasificación", "¿Cómo justificás la elección del umbral de clasificación?"),
    ("me gustaría oírte razonar si un agente reactivo necesita memoria", "¿Un agente reactivo necesita memoria?"),
    ("bien con eso alcanza, pasemos a tu interpretación de la matriz de confusión", "¿Cómo interpretás la matriz de confusión?"),
    ("tu explicación del jardín desvanecido aplicada a una red profunda", "¿Cómo explicarías el desvanecimiento del gradiente en una red profunda?"),
    ("mostrame tu razonamiento para preferir validación cruzada estratificada", "¿Por qué preferirías la validación cruzada estratificada?"),
    ("el F1 combina precisión y recall mediante una media armónica", None),
    ("está muy bien que hayas explicado el sobreajuste con esos ejemplos", None),
    ("volvemos a ese tema en el próximo parcial", None),
    ("tu razonamiento sobre el umbral fue correcto y estuvo bien fundamentado", None),
    ("hoy quería escuchar ejemplos pero ya los diste todos", None),
    ("la precisión fue la métrica más clara en tu explicación", None),
)


AUDIT_FEEDBACK = (
    "Tu respuesta estuvo bien porque explicaste que es una pila FIFO",
    "Te faltó explicar cuál es la idea central",
    "Eso fue un ejemplo de una buena respuesta",
    "Te quedó muy buena la respuesta sin tecnicismos",
    "Ahora que es viernes pasamos al siguiente tema",
)


def _session(request, **kwargs):
    events = []
    session = live.InterviewLiveSession(
        "## Métricas de clasificación\nTexto privado del material",
        lambda _: None, events.append, lambda _: None, mode="resolver",
        question_classifier=QuestionClassifier(request=request, **kwargs),
    )
    session._api_key = "test-key"
    session._run_coach = AsyncMock()
    return session, events


def _flush(session, text):
    session._utterance_buf = text
    session._last_transcript_ts = asyncio.get_running_loop().time()
    session._flush_utterance()


async def _settle(session):
    await session._question_classifier.drain()
    if session._coach_task:
        await session._coach_task


def _response(question):
    return json.dumps({"es_pregunta": question is not None, "pregunta": question or ""})


@pytest.mark.parametrize("text", ["¿Qué es una matriz de confusión?", "claro exacto", "dale", "bien", "sí claro dale perfecto bien"])
def test_fast_rule_or_short_ack_has_no_request(text):
    async def replay():
        request = Mock()
        session, events = _session(request)
        _flush(session, text)
        await _settle(session)
        request.assert_not_called()
        assert len(events) == session._run_coach.await_count == int(text.startswith("¿"))

    asyncio.run(replay())


@pytest.mark.parametrize("text,question", HARD_TURNS)
def test_hybrid_closed_turn(text, question):
    async def replay():
        request = Mock(return_value=_response(question))
        session, events = _session(request)
        rules = live.interpret_question_candidate(text, material=session._context, permissive=True)
        _flush(session, text)
        session._flush_utterance()  # Watchdog ticks again without a new turn.
        await _settle(session)
        if rules.question:
            request.assert_not_called()
            expected = rules.question
        else:
            request.assert_called_once()
            payload, timeout = request.call_args.args
            assert json.loads(payload) == {"turno": text, "tema": "Métricas de clasificación"}
            assert 0 < timeout <= 1.5
            expected = question
        assert len(events) == session._run_coach.await_count == int(expected is not None)
        assert len(session._history) == int(expected is not None)
        if expected:
            assert session._run_coach.call_args.args[0] == expected
            assert events[0].pregunta_es.endswith(expected)

    asyncio.run(replay())


@pytest.mark.parametrize("text", AUDIT_FEEDBACK)
def test_feedback_needs_llm_and_fails_closed(text):
    async def replay():
        request = Mock(return_value=_response(None))
        for classifier in (request, None, Mock(side_effect=TimeoutError)):
            session, events = _session(classifier)
            _flush(session, text)
            await _settle(session)
            assert not events and not session._history
            session._run_coach.assert_not_awaited()
            if classifier is not None:
                classifier.assert_called_once()

    asyncio.run(replay())


def test_rejected_feedback_never_reaches_coach_history():
    async def replay():
        session, _ = _session(Mock(return_value=_response(None)))
        _flush(session, AUDIT_FEEDBACK[0])
        await _settle(session)
        _flush(session, "¿Qué es una matriz de confusión?")
        await _settle(session)
        assert session._history == ["ENTREVISTADOR: ¿Qué es una matriz de confusión?"]

    asyncio.run(replay())


def test_bounded_antecedent_attaches_only_to_valid_question():
    async def replay():
        session, _ = _session(Mock(return_value=_response(None)))
        _flush(session, "Si lambda es igual a mu en una cola M/M/1")
        await _settle(session)
        assert not session._history
        _flush(session, "¿Es estable o no?")
        await _settle(session)
        assert session._history == [
            "ANTECEDENTE: Si lambda es igual a mu en una cola M/M/1",
            "ENTREVISTADOR: ¿Es estable o no?",
        ]

    asyncio.run(replay())


def test_normalized_cache_reuses_decision_for_a_later_turn():
    async def replay():
        text, question = HARD_TURNS[0]
        request = Mock(return_value=_response(question))
        session, _ = _session(request)
        _flush(session, text)
        await _settle(session)
        _flush(session, f"  {text.upper().replace(' ', '  ')}.  ")
        await _settle(session)
        request.assert_called_once()
        assert session._run_coach.await_count == 2

    asyncio.run(replay())


def test_deadline_ignores_late_answer_without_blocking_loop():
    release = threading.Event()
    started = threading.Event()

    def delayed(*_):
        started.set()
        release.wait(2)
        return _response(HARD_TURNS[0][1])

    async def replay():
        session, events = _session(delayed, timeout=0.05)
        try:
            _flush(session, HARD_TURNS[0][0])
            await asyncio.wait_for(_settle(session), 0.5)
            assert started.is_set() and not release.is_set()
            assert not events and session._run_coach.await_count == 0
        finally:
            release.set()
        await asyncio.sleep(0)
        assert not events and session._run_coach.await_count == 0

    asyncio.run(replay())


@pytest.mark.parametrize("value", ['{"es_pregunta":"false","pregunta":"¿Una pregunta?"}', '{"es_pregunta":true,"pregunta":""}', 'sin JSON'])
def test_invalid_provider_json_falls_back_to_rules(value):
    async def replay():
        request = Mock(return_value=value)
        session, events = _session(request)
        _flush(session, HARD_TURNS[0][0])
        await _settle(session)
        request.assert_called_once()
        assert not events and session._run_coach.await_count == 0

    asyncio.run(replay())
