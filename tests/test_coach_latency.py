import io
import json
import time
from unittest import mock

import numpy as np
import pytest

from infrastructure.services import interview_live, groq_provider, nvidia_provider, provider_keys
from presentation.views.interview_frame import CandidateListener


def test_turn_deadline_suppresses_late_partials():
    from infrastructure.services.coach_runtime import CoachSession, bounded_turn

    session = CoachSession()
    partials = []

    def slow(on_partial=None):
        time.sleep(0.15)
        on_partial('late')

    start = time.monotonic()
    with pytest.raises(TimeoutError):
        bounded_turn(slow, 0.03, session, on_partial=partials.append)
    assert time.monotonic() - start < 0.12
    time.sleep(0.17)
    assert partials == []


@pytest.mark.parametrize('provider', [groq_provider, nvidia_provider])
def test_openai_stream_publishes_before_completion(provider):
    def event(text):
        return ('data: ' + json.dumps({'choices': [{'delta': {'content': text}}]}) + '\n\n').encode()

    response = io.BytesIO(event('R: Una respuesta ') + event('clara.\nA: Ejemplo.') + b'data: [DONE]\n\n')
    response.__enter__ = lambda: response
    partials = []
    with mock.patch.object(provider_keys.urllib.request, 'urlopen', return_value=response) as request:
        text = provider._request('test-key', 'pregunta', 270, on_partial=partials.append)
    assert json.loads(request.call_args.args[0].data)['stream'] is True
    assert partials[0] == 'R: Una respuesta '
    assert text == 'R: Una respuesta clara.\nA: Ejemplo.'


def test_obsolete_microphone_result_is_discarded():
    import config

    output = []
    listener = CandidateListener(output.append, mock.Mock())
    listener._queue_audio(np.ones(16000, dtype=np.float32))
    service = mock.Mock()

    def transcribe(*args, **kwargs):
        listener.resume()
        listener._stop.set()
        return ['texto viejo'], None

    service.transcribe_array.side_effect = transcribe
    with mock.patch.object(config, 'transcription_service', service):
        listener._transcribe_loop()
    assert output == []


def test_failed_fallback_not_retried_in_same_session():
    from infrastructure.services import coach_runtime
    from infrastructure.services.coach_runtime import CoachSession, bounded_turn

    clock = [100.0]
    provider = mock.Mock()
    provider.generate.side_effect = RuntimeError('503')
    session = CoachSession()
    with (
        mock.patch.object(interview_live, '_fallback_providers', return_value=[('Groq', provider)]),
        mock.patch.object(coach_runtime, '_now', side_effect=lambda: clock[0]),
    ):
        for _ in range(2):
            with pytest.raises(interview_live.CoachUnavailable):
                bounded_turn(lambda: interview_live._fallback_assist('p', 'entrevista', 'test'), 1, session)
        assert provider.generate.call_count == 1
        assert 'Groq' not in session.failed
        clock[0] += coach_runtime.COOLDOWN_SECONDS + 1.0
        with pytest.raises(interview_live.CoachUnavailable):
            bounded_turn(lambda: interview_live._fallback_assist('p', 'entrevista', 'test'), 1, session)
        assert provider.generate.call_count == 2

    perm_provider = mock.Mock()
    perm_provider.generate.side_effect = RuntimeError('401 Invalid API Key')
    perm_session = CoachSession()
    with (
        mock.patch.object(interview_live, '_fallback_providers', return_value=[('Groq', perm_provider)]),
        mock.patch.object(coach_runtime, '_now', side_effect=lambda: clock[0]),
    ):
        with pytest.raises(interview_live.CoachUnavailable):
            bounded_turn(lambda: interview_live._fallback_assist('p', 'entrevista', 'test'), 1, perm_session)
        clock[0] += coach_runtime.COOLDOWN_SECONDS + 100.0
        with pytest.raises(interview_live.CoachUnavailable):
            bounded_turn(lambda: interview_live._fallback_assist('p', 'entrevista', 'test'), 1, perm_session)
    assert 'Groq' in perm_session.failed
    assert perm_provider.generate.call_count == 1


def test_failed_gemini_not_retried_in_session():
    from infrastructure.services import coach_runtime
    from infrastructure.services.coach_runtime import CoachSession

    clock = [200.0]
    session = CoachSession()
    client = mock.Mock()
    client.models.generate_content_stream.side_effect = RuntimeError('503 UNAVAILABLE')
    with (
        mock.patch.object(interview_live.gemini_keys.pool, 'available', return_value=['k']),
        mock.patch.object(interview_live, '_get_client', return_value=client),
        mock.patch.object(interview_live, 'COACH_MODELS', ['model']),
        mock.patch.object(interview_live, '_broken_models', set()),
        mock.patch.object(interview_live, '_fallback_providers', return_value=[]),
        mock.patch.object(coach_runtime, '_now', side_effect=lambda: clock[0]),
    ):
        for _ in range(2):
            with pytest.raises(interview_live.CoachUnavailable):
                interview_live.coach_assist('ctx', 'question', session=session)
        assert client.models.generate_content_stream.call_count == 1
        assert 'Gemini' not in session.failed
        clock[0] += coach_runtime.COOLDOWN_SECONDS + 1.0
        with pytest.raises(interview_live.CoachUnavailable):
            interview_live.coach_assist('ctx', 'question', session=session)
        assert client.models.generate_content_stream.call_count == 2

    perm_session = CoachSession()
    perm_client = mock.Mock()
    perm_client.models.generate_content_stream.side_effect = RuntimeError('403 PERMISSION_DENIED')
    with (
        mock.patch.object(interview_live.gemini_keys.pool, 'available', return_value=['k']),
        mock.patch.object(interview_live, '_get_client', return_value=perm_client),
        mock.patch.object(interview_live, 'COACH_MODELS', ['model']),
        mock.patch.object(interview_live, '_broken_models', set()),
        mock.patch.object(interview_live, '_fallback_providers', return_value=[]),
        mock.patch.object(coach_runtime, '_now', side_effect=lambda: clock[0]),
    ):
        with pytest.raises(interview_live.CoachUnavailable):
            interview_live.coach_assist('ctx', 'question', session=perm_session)
        clock[0] += coach_runtime.COOLDOWN_SECONDS + 100.0
        with pytest.raises(interview_live.CoachUnavailable):
            interview_live.coach_assist('ctx', 'question', session=perm_session)
    assert 'Gemini' in perm_session.failed
    assert perm_client.models.generate_content_stream.call_count == 1


def test_gemini_timeout_falls_back_to_groq_within_turn_and_recovers_after_cooldown():
    from types import SimpleNamespace
    from infrastructure.services import coach_runtime
    from infrastructure.services.coach_runtime import CoachSession

    clock = [300.0]
    session = CoachSession()
    calls = [0]

    def gemini_stream(*, model, contents, config):
        calls[0] += 1
        if calls[0] == 1:
            time.sleep(0.25)
        return iter([SimpleNamespace(text='R: Gemini recuperado luego del cooldown.\n')])

    client = mock.Mock()
    client.models.generate_content_stream.side_effect = gemini_stream
    groq = mock.Mock()
    groq.generate.return_value = 'R: Respuesta rápida desde Groq dentro del turno.\n'

    with (
        mock.patch.object(interview_live.gemini_keys.pool, 'available', return_value=['k1', 'k2']),
        mock.patch.object(interview_live, '_get_client', return_value=client),
        mock.patch.object(interview_live, 'COACH_MODELS', ['m1', 'm2']),
        mock.patch.object(interview_live, '_broken_models', set()),
        mock.patch.object(interview_live, '_fallback_providers', return_value=[('Groq', groq)]),
        mock.patch.object(coach_runtime, 'TURN_SECONDS', 0.24),
        mock.patch.object(coach_runtime, 'GEMINI_SECONDS', 0.08),
        mock.patch.object(coach_runtime, 'PROVIDER_SECONDS', 0.12),
        mock.patch.object(coach_runtime, '_now', side_effect=lambda: clock[0]),
    ):
        first = interview_live.coach_assist('ctx', '¿Qué es un proceso?', session=session)
        assert first is not None
        assert first.provider == 'Groq'
        assert 'Gemini' not in session.failed
        assert calls[0] == 1

        second = interview_live.coach_assist('ctx', 'Segunda pregunta en cooldown', session=session)
        assert second is not None
        assert second.provider == 'Groq'
        assert calls[0] == 1

        clock[0] += coach_runtime.COOLDOWN_SECONDS + 1.0
        third = interview_live.coach_assist('ctx', 'Tercera pregunta tras cooldown', session=session)
        assert third is not None
        assert third.provider == 'Gemini'
        assert calls[0] == 2


def test_session_start_warms_up_gemini_client_in_daemon_thread():
    from infrastructure.services import coach_runtime

    warmed = []
    with (
        mock.patch.object(interview_live, 'is_configured', return_value=True),
        mock.patch.object(interview_live.gemini_keys.pool, 'current', return_value='warm-key'),
        mock.patch.object(interview_live, '_get_client', side_effect=lambda g, k: warmed.append(k)),
        mock.patch.object(interview_live.InterviewLiveSession, '_thread_main', side_effect=lambda: None),
    ):
        live = interview_live.InterviewLiveSession('ctx', lambda _: None, lambda _: None, lambda _: None)
        live.start()
        deadline = time.perf_counter() + 2.0
        while not warmed and time.perf_counter() < deadline:
            time.sleep(0.01)
        live.stop()
    assert warmed == ['warm-key']
    thread = coach_runtime.warmup_gemini()
    assert thread.daemon is True


def test_coach_global_deadline_with_slow_provider():
    from infrastructure.services import coach_runtime

    partials = []
    provider = mock.Mock()

    def slow(*args, on_partial=None, **kwargs):
        time.sleep(0.15)
        on_partial('R: texto tardío')
        return 'R: texto tardío'

    provider.generate.side_effect = slow
    with (
        mock.patch.object(interview_live.gemini_keys.pool, 'available', return_value=[]),
        mock.patch.object(interview_live, '_fallback_providers', return_value=[('Groq', provider)]),
        mock.patch.object(coach_runtime, 'TURN_SECONDS', 0.03),
    ):
        start = time.perf_counter()
        with pytest.raises(interview_live.CoachUnavailable):
            interview_live.coach_assist('ctx', 'question', on_partial=partials.append)
        assert time.perf_counter() - start < 0.12
        time.sleep(0.17)
    assert partials == []


def test_microphone_first_window_is_one_and_half_seconds():
    from presentation.views import interview_frame

    listener = CandidateListener(mock.Mock(), mock.Mock())
    mic = mock.MagicMock()
    recorder = mic.recorder.return_value.__enter__.return_value
    reads = []
    queued_at = []

    def capture(numframes):
        reads.append(numframes)
        if len(reads) == 3:
            listener._stop.set()
        return np.ones((numframes, 1), dtype=np.float32)

    recorder.record.side_effect = capture
    with (
        mock.patch.object(interview_frame.sc, 'default_microphone', return_value=mic),
        mock.patch.object(listener, '_queue_audio', side_effect=lambda audio: queued_at.append(len(reads))),
    ):
        listener._run(None, None)
    assert reads == [8000, 8000, 8000]
    assert queued_at[0] == 3
