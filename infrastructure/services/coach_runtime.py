import functools
import inspect
import os
import queue
import threading
import time
from dataclasses import dataclass, field

TURN_SECONDS = float(os.getenv('COACH_TURN_BUDGET_SECONDS', '8'))
PROVIDER_SECONDS = float(os.getenv('COACH_PROVIDER_BUDGET_SECONDS', '3'))
_local = threading.local()


@dataclass
class CoachSession:
    failed: set[str] = field(default_factory=set)


def context():
    return getattr(_local, 'turn', None)


def remaining(default):
    turn = context()
    return max(0.0, turn[0] - time.perf_counter()) if turn else default


def failed(name):
    turn = context()
    return bool(turn and name in turn[1].failed)


def disable(name):
    turn = context()
    if turn:
        turn[1].failed.add(name)


def bounded_turn(fn, seconds, session, **kwargs):
    deadline = time.perf_counter() + seconds
    result = queue.Queue(maxsize=1)
    active = threading.Event()
    active.set()
    callback = kwargs.get('on_partial')
    if callback:
        kwargs['on_partial'] = lambda value: callback(value) if active.is_set() and time.perf_counter() < deadline else None

    def run():
        _local.turn = (deadline, session)
        try:
            result.put((True, fn(**kwargs)))
        except Exception as exc:
            result.put((False, exc))
        finally:
            del _local.turn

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
        from infrastructure.services.interview_live import CoachUnavailable
        try:
            return bounded_turn(fn, TURN_SECONDS, session or CoachSession(), **inspect.signature(fn).bind(*args, **kwargs).arguments)
        except TimeoutError as exc:
            raise CoachUnavailable(str(exc)) from exc
    return wrapped


def provider_call(name, fn, on_partial=None):
    turn = context()
    if turn is None:
        return fn(on_partial)
    deadline, session = turn
    if name in session.failed:
        raise TimeoutError(f'{name} deshabilitado en esta sesión')
    seconds = min(PROVIDER_SECONDS, max(0.0, deadline - time.perf_counter()))
    try:
        return bounded_turn(fn, seconds, session, on_partial=on_partial)
    except TimeoutError:
        session.failed.add(name)
        raise
