import threading
from pathlib import Path

from core.domain.diligencia import ReportEvent, Turn
from presentation.controllers.diligencia import DiligenciaController, ModelServiceCache


class FakeService:
    def __init__(self, name, segments=((0.0, 1.0, "hola"),)):
        self.name = name
        self.segments = list(segments)
        self.seen = []

    def transcribe_file_segments(self, file_path, language, translate, progress_cb=None, should_continue=None):
        self.seen.append((file_path, language, translate))
        if progress_cb:
            progress_cb(1.0)
        return self.segments


def _controller(services, cleaner=None):
    return DiligenciaController(lambda model: services[model], audio_cleaner=cleaner)


def test_runs_selected_audio_with_injected_service(tmp_path: Path):
    audio = tmp_path / "B-1.wav"
    audio.touch()
    progress = []
    services = {"small": FakeService("small")}
    events = _controller(services).transcribe_report_events(
        [audio], "es", "small", on_progress=lambda *args: progress.append(args), clean_audio=False)
    assert events[0].transcript == "A: hola"
    assert events[0].duration_s == 1.0
    assert events[0].turns[0].speaker == "A"
    assert progress == [(1, 1, 1.0)]
    assert services["small"].seen == [(str(audio), "es", False)]


def test_models_by_path_applies_per_audio():
    services = {"small": FakeService("small"), "medium": FakeService("medium")}
    _controller(services).transcribe_report_events(
        ["one.wav", "two.wav"], "es", "small", models_by_path={"one.wav": "medium"}, clean_audio=False)
    assert [s[0] for s in services["medium"].seen] == ["one.wav"]
    assert [s[0] for s in services["small"].seen] == ["two.wav"]


def test_auto_language_becomes_none():
    services = {"small": FakeService("small")}
    _controller(services).transcribe_report_events(["a.wav"], "auto", "small", clean_audio=False)
    assert services["small"].seen[0][1] is None


def test_clean_audio_transcribes_temp_file_and_removes_it(tmp_path: Path):
    cleaned = tmp_path / "limpio.wav"
    cleaned.touch()
    services = {"small": FakeService("small")}
    _controller(services, cleaner=lambda path: cleaned).transcribe_report_events(["a.wav"], "es", "small")
    assert services["small"].seen[0][0] == str(cleaned)
    assert not cleaned.exists()


def test_cancel_before_start_returns_nothing():
    cancel = threading.Event()
    cancel.set()
    services = {"small": FakeService("small")}
    assert _controller(services).transcribe_report_events(["a.wav"], "es", "small", cancel_event=cancel, clean_audio=False) == []
    assert services["small"].seen == []


def test_toggle_and_rename_speakers():
    value = ReportEvent("s", {}, outcome="transcribe", turns=[Turn(0, 1, "A", "hola")])
    DiligenciaController.toggle_speaker(value, 0)
    DiligenciaController.set_speaker_names(value, "Ana", "Luis")
    assert value.turns[0].speaker == "B"
    assert (value.speaker_a, value.speaker_b) == ("Ana", "Luis")
    assert DiligenciaController.merged_dialogue(value) == [("B", "hola")]


def test_model_cache_is_lazy_and_reuses_instances():
    created = []
    cache = ModelServiceCache(lambda size: created.append(size) or object(), seed={"small": "seed"})
    assert created == []
    assert cache("small") == "seed"
    assert cache("medium") is cache("medium")
    assert created == ["medium"]
