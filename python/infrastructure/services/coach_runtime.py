"""Presupuestos de tiempo, cooldowns, rotación de errores y warmup del coach."""

import functools
import inspect
import os
import queue
import re
import threading
import time
from dataclasses import dataclass, field

TURN_SECONDS = float(os.getenv('COACH_TURN_BUDGET_SECONDS', '8'))
GEMINI_SECONDS = float(os.getenv('COACH_GEMINI_TURN_SECONDS', '4'))
PROVIDER_SECONDS = float(os.getenv('COACH_PROVIDER_BUDGET_SECONDS', '3'))
COOLDOWN_SECONDS = float(os.getenv('COACH_PROVIDER_COOLDOWN_SECONDS', '20'))
INVALID_COACH_MODELS = frozenset({
    'gemini-2.0-flash-lite',
    'gemini-flash-lite-latest',
    'gemini-flash-latest',
})
_AUTH_RE = re.compile(
    r'\b(401|403)\b|unauthenticated|permission[_ ]denied'
    r'|invalid[_ ]api[_ ]key|api[_ ]key[_ ](?:invalid|not valid)'
)
_NOT_FOUND_RE = re.compile(
    r'\b404\b|not[_ ]found|no longer available|does not exist|decommissioned'
)
_QUOTA_RE = re.compile(r'\b429\b|resource_exhausted|quota|rate[_ ]limit')
_TRANSIENT_RE = re.compile(
    r'\b(408|429|500|502|503|504)\b|timed? ?out|unavailable|overloaded'
    r'|bad gateway|gateway timeout|connection|temporarily'
)
_local = threading.local()


@dataclass
class CoachSession:
    failed: set[str] = field(default_factory=set)
    cooldowns: dict[str, float] = field(default_factory=dict)


def _now() -> float:
    return time.monotonic()


def filter_coach_models(models) -> list[str]:
    return [m for m in models if m and m not in INVALID_COACH_MODELS]


def context():
    return getattr(_local, 'turn', None)


def _current_session(session=None):
    if session is not None:
        return session
    turn = context()
    return turn[1] if turn else None


def remaining(default):
    turn = context()
    return max(0.0, turn[0] - time.perf_counter()) if turn else default


def failed(name, session=None) -> bool:
    active = _current_session(session)
    return bool(active and name in active.failed)


def in_cooldown(name, session=None) -> bool:
    active = _current_session(session)
    if not active or name not in active.cooldowns:
        return False
    if _now() < active.cooldowns[name]:
        return True
    active.cooldowns.pop(name, None)
    return False


def unavailable(name, session=None) -> bool:
    return failed(name, session) or in_cooldown(name, session)


def disable(name, session=None) -> None:
    active = _current_session(session)
    if active:
        active.failed.add(name)
        active.cooldowns.pop(name, None)


def cooldown(name, session=None, seconds: float | None = None) -> None:
    active = _current_session(session)
    if active and name not in active.failed:
        duration = COOLDOWN_SECONDS if seconds is None else seconds
        active.cooldowns[name] = _now() + duration


def select_key(key: str) -> bool:
    if failed(f'Gemini:key:{key}'):
        return False
    _local.key = key
    return True


def model_unavailable(key: str, model: str) -> bool:
    return (
        unavailable('Gemini')
        or unavailable(f'Gemini:model:{model}')
        or unavailable(f'Gemini:{key}:{model}')
    )


def is_permanent_error(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return False
    detail = str(exc).lower()
    return bool(_AUTH_RE.search(detail) or _NOT_FOUND_RE.search(detail))


def is_transient_error(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    detail = str(exc).lower()
    return bool(_QUOTA_RE.search(detail) or _TRANSIENT_RE.search(detail))


def _record_gemini_error(session: CoachSession, exc: BaseException, key: str, model: str) -> None:
    detail = str(exc).lower()
    if _AUTH_RE.search(detail):
        disable(f'Gemini:key:{key}' if key else 'Gemini', session)
    elif _NOT_FOUND_RE.search(detail):
        disable(f'Gemini:model:{model}' if model else 'Gemini', session)
    elif _QUOTA_RE.search(detail):
        cooldown(f'Gemini:{key}:{model}' if (key or model) else 'Gemini', session)
    elif is_transient_error(exc):
        if model:
            cooldown(f'Gemini:model:{model}', session)
        cooldown(f'Gemini:{key}:{model}' if (key or model) else 'Gemini', session)


def _record_error(session: CoachSession, name: str, exc: BaseException, model: str) -> None:
    if name == 'Gemini':
        _record_gemini_error(session, exc, getattr(_local, 'key', ''), model)
        return
    if is_permanent_error(exc):
        disable(name, session)
    else:
        cooldown(name, session)


def finish_gemini_turn(keys, models, broken_models) -> None:
    active = _current_session()
    if not active:
        return
    dead_keys = bool(keys) and all(f'Gemini:key:{k}' in active.failed for k in keys)
    dead_models = bool(models) and all(
        m in broken_models or f'Gemini:model:{m}' in active.failed for m in models
    )
    if dead_keys or dead_models:
        disable('Gemini', active)
    else:
        cooldown('Gemini', active)


def _provider_budget(name: str, deadline: float, gemini_deadline: float) -> float:
    now = time.perf_counter()
    if name == 'Gemini':
        return min(GEMINI_SECONDS, max(0.0, gemini_deadline - now))
    return min(PROVIDER_SECONDS, max(0.0, deadline - now))


def bounded_turn(fn, seconds, session, *, gemini_seconds=None, **kwargs):
    start = time.perf_counter()
    deadline = start + seconds
    g_deadline = deadline if gemini_seconds is None else min(deadline, start + gemini_seconds)
    result = queue.Queue(maxsize=1)
    active = threading.Event()
    active.set()
    callback = kwargs.get('on_partial')
    if callback:
        kwargs['on_partial'] = (
            lambda value: callback(value)
            if active.is_set() and time.perf_counter() < deadline
            else None
        )

    def run():
        _local.turn = (deadline, session, g_deadline)
        try:
            result.put((True, fn(**kwargs)))
        except Exception as exc:
            result.put((False, exc))
        finally:
            _local.__dict__.pop('turn', None)
            _local.__dict__.pop('key', None)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    try:
        ok, value = result.get(timeout=max(0.0, deadline - time.perf_counter()))
    except queue.Empty:
        raise TimeoutError('Se agotó el tiempo del turno del coach') from None
    finally:
        active.clear()
    if not ok:
        raise value
    return value


def turn_deadline(fn):
    @functools.wraps(fn)
    def wrapped(*args, session=None, **kwargs):
        from infrastructure.services import interview_live

        has_fb = interview_live.has_fallback_provider()
        g_seconds = min(GEMINI_SECONDS, TURN_SECONDS * 0.5) if has_fb else TURN_SECONDS
        bound = inspect.signature(fn).bind(*args, **kwargs).arguments
        try:
            return bounded_turn(
                fn, TURN_SECONDS, session or CoachSession(), gemini_seconds=g_seconds, **bound
            )
        except TimeoutError as exc:
            raise interview_live.CoachUnavailable(str(exc)) from exc

    return wrapped


def _check_provider_ready(session: CoachSession, name: str, key: str, model: str) -> None:
    slot = f'{name}:{key}:{model}' if (key or model) else name
    if (
        failed(name, session)
        or failed(slot, session)
        or (key and failed(f'{name}:key:{key}', session))
        or (model and failed(f'{name}:model:{model}', session))
    ):
        raise TimeoutError(f'{name} deshabilitado en esta sesión')
    if (
        in_cooldown(name, session)
        or in_cooldown(slot, session)
        or (model and in_cooldown(f'{name}:model:{model}', session))
    ):
        raise TimeoutError(f'{name} en enfriamiento temporal')


def provider_call(name, fn, on_partial=None, *, model=''):
    turn = context()
    if turn is None:
        return fn(on_partial)
    deadline, session, gemini_deadline = turn
    key = getattr(_local, 'key', '') if name == 'Gemini' else ''
    _check_provider_ready(session, name, key, model)
    seconds = _provider_budget(name, deadline, gemini_deadline)
    if seconds <= 0.0:
        cooldown(name, session)
        raise TimeoutError(f'Se agotó el presupuesto de {name} en este turno')
    try:
        return bounded_turn(fn, seconds, session, on_partial=on_partial)
    except TimeoutError:
        if name == 'Gemini':
            if model:
                cooldown(f'Gemini:model:{model}', session)
            cooldown(f'Gemini:{key}:{model}' if (key or model) else 'Gemini', session)
            if time.perf_counter() >= gemini_deadline:
                cooldown('Gemini', session)
        else:
            cooldown(name, session)
        raise
    except Exception as exc:
        _record_error(session, name, exc, model)
        raise


def _warmup_gemini_worker() -> None:
    try:
        from google import genai
        from infrastructure.services import gemini_keys, interview_live

        key = gemini_keys.pool.current()
        if key:
            interview_live._get_client(genai, key)
    except Exception:
        return


def warmup_gemini() -> threading.Thread:
    worker = threading.Thread(target=_warmup_gemini_worker, name='coach-gemini-warmup', daemon=True)
    worker.start()
    return worker
