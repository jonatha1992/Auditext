import io
import json
import time
from unittest import mock

import numpy as np
import pytest

from infrastructure.services import interview_live, groq_provider, nvidia_provider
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
    with mock.patch.object(provider.urllib.request, 'urlopen', return_value=response) as request:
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
    from infrastructure.services.coach_runtime import CoachSession, bounded_turn

    provider = mock.Mock()
    provider.generate.side_effect = RuntimeError('503')
    session = CoachSession()
    with mock.patch.object(interview_live, '_fallback_providers', return_value=[('Groq', provider)]):
        for _ in range(2):
            with pytest.raises(interview_live.CoachUnavailable):
                bounded_turn(lambda: interview_live._fallback_assist('p', 'entrevista', 'test'), 1, session)
    assert provider.generate.call_count == 1


def test_failed_gemini_not_retried_in_session():
    from infrastructure.services.coach_runtime import CoachSession

    session = CoachSession()
    client = mock.Mock()
    client.models.generate_content_stream.side_effect = RuntimeError('503 UNAVAILABLE')
    with (
        mock.patch.object(interview_live.gemini_keys.pool, 'available', return_value=['k']),
        mock.patch.object(interview_live, '_get_client', return_value=client),
        mock.patch.object(interview_live, 'COACH_MODELS', ['model']),
        mock.patch.object(interview_live, '_broken_models', set()),
        mock.patch.object(interview_live, '_fallback_providers', return_value=[]),
    ):
        for _ in range(2):
            with pytest.raises(interview_live.CoachUnavailable):
                interview_live.coach_assist('ctx', 'question', session=session)
    assert client.models.generate_content_stream.call_count == 1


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
