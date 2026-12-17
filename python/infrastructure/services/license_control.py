"""Control remoto de licencia (opcional): verificación HMAC independiente de la UI.

Sin CONTROL_SIGNING_SECRET no se hace ninguna consulta y la app funciona normal.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import threading
import urllib.request
from pathlib import Path
from typing import Callable

APP_ID = "7f920191-18f7-465f-b5a4-3cf518b1c198"
BASE_URL = "https://control.tecnofusion.dev"
SUSPENDED_MESSAGE = "Licencia suspendida, contactá al administrador"
_LOG = logging.getLogger(__name__)


def default_state_path() -> Path:
    root = os.environ.get("LOCALAPPDATA")
    base = Path(root) if root else Path.home() / ".local" / "share"
    return base / "auditext" / "license_blocked"


def verify_response(token: str, secret: bytes | str) -> dict | None:
    """Verifica el HMAC sobre el cuerpo codificado exacto y recién entonces lo decodifica."""
    try:
        body_part, mac_part = token.split(".")
        key = secret.encode() if isinstance(secret, str) else secret
        expected = hmac.new(key, body_part.encode("ascii"), hashlib.sha256).digest()
        received_mac = base64.urlsafe_b64decode((mac_part + "=" * (-len(mac_part) % 4)).encode("ascii"))
        if not hmac.compare_digest(expected, received_mac):
            return None
        payload = json.loads(base64.urlsafe_b64decode((body_part + "=" * (-len(body_part) % 4)).encode("ascii")))
        return payload if isinstance(payload, dict) else None
    except (ValueError, UnicodeError, TypeError):
        return None


def check_license(secret: str, opener: Callable = urllib.request.urlopen) -> dict | None:
    body = json.dumps({"appId": APP_ID, "unidad": "desktop", "version": "1"}).encode()
    # User-Agent propio: Cloudflare rechaza (403) el agente por defecto de urllib.
    headers = {"Content-Type": "application/json", "User-Agent": "auditext/1"}
    request = urllib.request.Request(f"{BASE_URL}/v1/check", data=body, headers=headers, method="POST")
    try:
        with opener(request, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
        token = data.get("firma") if isinstance(data, dict) else None
        result = verify_response(token, secret) if isinstance(token, str) else None
        if result and result.get("appId") == APP_ID:
            return result
    except (OSError, ValueError, UnicodeError) as exc:
        _LOG.warning("Remote license check unavailable: %s", exc)
    return None


class LicenseMonitor:
    def __init__(self, schedule: Callable, set_blocked: Callable[[bool], None], state_path: Path | None = None,
                 secret: str | None = None, checker: Callable[[str], dict | None] = check_license) -> None:
        self._schedule = schedule
        self._set_blocked = set_blocked
        self._state_path = state_path or default_state_path()
        self._secret = secret if secret is not None else os.environ.get("CONTROL_SIGNING_SECRET")
        self._checker = checker
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._state_path.exists():
            self._schedule(0, self._set_blocked, True)
        if not self._secret:
            _LOG.info("CONTROL_SIGNING_SECRET ausente; control remoto de licencia desactivado")
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="license-check")
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            result = self._checker(self._secret)
            if result is not None and result.get("appId") == APP_ID and isinstance(result.get("activa"), bool):
                blocked = not result["activa"]
                try:
                    if blocked:
                        self._state_path.parent.mkdir(parents=True, exist_ok=True)
                        self._state_path.write_text("blocked", encoding="utf-8")
                    else:
                        self._state_path.unlink(missing_ok=True)
                except OSError as exc:
                    _LOG.warning("Could not persist license state: %s", exc)
                self._schedule(0, self._set_blocked, blocked)
            self._stop.wait(24 * 60 * 60)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
