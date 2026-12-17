import base64
import hashlib
import hmac
import json

from infrastructure.services import license_control as lc

SECRET = b"test-secret"


def node_style_signature(payload: dict) -> str:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    encoded = base64.urlsafe_b64encode(body).decode().rstrip("=")
    mac = base64.urlsafe_b64encode(hmac.new(SECRET, encoded.encode(), hashlib.sha256).digest()).decode().rstrip("=")
    return f"{encoded}.{mac}"


def test_verifies_node_json_stringify_signature_without_reserializing():
    payload = {"appId": lc.APP_ID, "activa": False, "graceDias": 3, "mensaje": "á", "ts": "2026-10-26T00:00:00Z"}
    assert lc.verify_response(node_style_signature(payload), SECRET) == payload


def test_rejects_tampered_and_ambiguous_tokens():
    encoded, _ = node_style_signature({"appId": "x"}).split(".")
    assert lc.verify_response(encoded + ".invalid", SECRET) is None
    assert lc.verify_response("a.b.c", SECRET) is None


class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_check_license_reads_firma_and_sends_own_user_agent():
    payload = {"appId": lc.APP_ID, "activa": False, "graceDias": 1, "mensaje": "x", "ts": "2026-10-26T00:00:00.000Z"}
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).rstrip(b"=").decode()
    mac = base64.urlsafe_b64encode(hmac.new(b"test-secret", body.encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    server_json = json.dumps({**payload, "firma": f"{body}.{mac}"}).encode()
    seen = {}

    def opener(request, timeout):
        seen["ua"] = request.get_header("User-agent")
        return _FakeResponse(server_json)

    result = lc.check_license("test-secret", opener=opener)
    assert result is not None and result["activa"] is False
    assert seen["ua"] and "Python-urllib" not in seen["ua"]


def test_check_license_returns_none_when_offline():
    def opener(request, timeout):
        raise OSError("offline")
    assert lc.check_license("s", opener=opener) is None


def test_monitor_without_secret_does_not_start_a_thread(tmp_path, monkeypatch):
    monkeypatch.delenv("CONTROL_SIGNING_SECRET", raising=False)
    calls = []
    monitor = lc.LicenseMonitor(lambda *a: calls.append(a), lambda b: None, state_path=tmp_path / "blocked")
    monitor.start()
    assert monitor._thread is None and calls == []
    monitor.stop()


def test_monitor_replays_persisted_block_without_secret(tmp_path, monkeypatch):
    monkeypatch.delenv("CONTROL_SIGNING_SECRET", raising=False)
    state = tmp_path / "blocked"
    state.write_text("blocked")
    calls = []
    lc.LicenseMonitor(lambda *a: calls.append(a), lambda b: None, state_path=state).start()
    assert calls and calls[0][2] is True


def test_monitor_persists_and_clears_block_state(tmp_path):
    state = tmp_path / "blocked"
    scheduled = []
    results = iter([{"appId": lc.APP_ID, "activa": False}, {"appId": lc.APP_ID, "activa": True}])
    monitor = lc.LicenseMonitor(lambda d, fn, flag: scheduled.append(flag), lambda b: None, state_path=state,
                                secret="s", checker=lambda secret: next(results))
    monitor._stop.wait = lambda _t: None
    monitor._stop.is_set = iter([False, False, True]).__next__
    monitor._run()
    assert scheduled == [True, False]
    assert not state.exists()
