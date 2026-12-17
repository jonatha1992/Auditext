import json

from infrastructure.services.call_analysis import CallAnalyzer, OllamaClient, suggest


class FakeLLM:
    def __init__(self, data=None):
        self.data = data
        self.calls = 0

    def analyze(self, text, model, timeout):
        self.calls += 1
        return self.data


def _ai(propuesta, summary="Resumen"):
    return {"summary": summary, "personas": [], "lugares": [], "horarios": [], "propuesta": propuesta}


def _offline(text, duration=10):
    return CallAnalyzer(FakeLLM()).suggest(text, duration, keywords=[])


class _Response:
    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return json.dumps(self._body).encode()


def test_deterministic_empty_greeting_and_numbers_skip_the_llm():
    llm = FakeLLM(_ai("transcribe"))
    analyzer = CallAnalyzer(llm)
    assert analyzer.suggest("").outcome == "negative"
    assert analyzer.suggest("Hola, chau").outcome == "negative"
    assert analyzer.suggest("123 456 789").outcome == "negative"
    assert llm.calls == 0


def test_keyword_matching_is_accent_and_case_insensitive():
    result = _offline("La GENDARMERÍA recibió el paquete")
    assert result.outcome == "review"
    assert set(result.keywords) == {"gendarmería", "paquete"}
    assert result.source == "reglas"


def test_llm_unavailable_falls_back_to_rules():
    result = _offline("Hablamos mañana sobre el partido de fútbol")
    assert (result.source, result.outcome, result.summary) == ("reglas", "transcribe", "")


def test_long_call_without_rule_falls_back_to_review():
    assert _offline("Hablamos mañana sobre el partido de fútbol", 61).outcome == "review"


def test_ai_cannot_degrade_keyword_or_long_event():
    analyzer = CallAnalyzer(FakeLLM(_ai("negative")))
    assert analyzer.suggest("Mencionó plata en la llamada").outcome == "review"
    assert analyzer.suggest("Hablamos mañana sobre el partido de fútbol", 61).outcome == "review"


def test_ai_summary_is_used_when_valid():
    result = CallAnalyzer(FakeLLM(_ai("transcribe", " Charla de fútbol "))).suggest("Hablamos mañana sobre el partido de fútbol")
    assert (result.source, result.summary) == ("ia", "Charla de fútbol")


def test_numbers_in_words_are_negative():
    assert _offline("Siete, uno, ocho, tres, siete.").outcome == "negative"


def test_greeting_then_real_talk_is_not_negative():
    assert _offline("Hola, ¿cómo andás? Mañana paso a buscar el auto por la casa de tu hermano.", 40).outcome != "negative"


def test_voicemail_and_goodbye_only_are_negative():
    assert _offline("El número que usted marcó no se encuentra disponible, deje su mensaje.").outcome == "negative"
    assert _offline("Adiós. Adiós. Chau.").outcome == "negative"


def test_ollama_client_rejects_invalid_json_and_connection_errors():
    invalid = OllamaClient(opener=lambda *_a, **_k: _Response({"response": '{"propuesta":"irrelevant"}'}))
    assert invalid.analyze("texto", "m", 0.01) is None

    def fail(*_a, **_k):
        raise OSError("offline")
    assert OllamaClient(opener=fail).analyze("texto", "m", 0.01) is None


def test_ollama_client_accepts_valid_payload_and_uses_short_timeout():
    seen = {}

    def opener(request, timeout):
        seen["timeout"] = timeout
        return _Response({"response": json.dumps(_ai("review"))})
    assert OllamaClient(opener=opener).analyze("texto", "m", 0.5) == _ai("review")
    assert seen["timeout"] == 0.5


def test_module_level_suggest_degrades_when_ollama_is_down(monkeypatch):
    def fail(*_a, **_k):
        raise OSError("offline")
    monkeypatch.setattr("urllib.request.urlopen", fail)
    assert suggest("Hablamos mañana sobre el partido de fútbol").source == "reglas"
