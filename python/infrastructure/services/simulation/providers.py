"""Provider budgets, Gemini key-pool retries, and fallback generation for simulations."""

from __future__ import annotations

import os

from config import logger

DEFAULT_MODEL = os.getenv("GEMINI_COACH_MODEL", "").strip() or "gemini-3.1-flash-lite"

# Un turno del simulacro se pide con el usuario mirando la pantalla, así que la
# llamada va acotada dos veces igual que en los demás proveedores: presupuesto
# total y presupuesto por tramo. Sin el techo, una rotación de claves con
# timeouts encadenados congela la app, que es peor que un error reintentable.
TOTAL_BUDGET_SECONDS = float(
    os.getenv("SIMULATION_TOTAL_BUDGET_SECONDS", "").strip() or 40.0
)
# 24 s, no 16: con el piso real de 10 s de Gemini (ver
# `_GEMINI_MIN_DEADLINE_SECONDS`) 16 s no alcanzaban ni para dos intentos, y un
# 503 transitorio en la primera key mataba el turno. La aritmética del peor
# caso, con los 40 s de `TOTAL_BUDGET_SECONDS`:
#
#   etapa Gemini, tope 24 s
#     intento 1: min(24, max(10, 12)) = 12 s  -> quedan 12
#     intento 2: min(12, max(10,  6)) = 10 s  -> quedan  2 -> bajo el piso, corta
#   consumo máximo de Gemini: 22 s (los 2 s sobrantes no alcanzan para nadie)
#
#   a la cadena de respaldo le quedan 40 - 22 = 18 s
#     Groq  : min(_DEFAULT_PROVIDER_BUDGET_SECONDS 12, 18) = 12 s -> quedan 6
#     NVIDIA: 6 >= _MIN_PROVIDER_SECONDS 4                  ->      6 s
#
# O sea que los dos respaldos siguen arrancando incluso si Gemini se come todo
# lo suyo. Subir la etapa a 24 s en vez de dejarla en 16 no es gratis pero sí
# barato: los 2 s de cola que quedan sin usar son el precio de que el segundo
# intento sea legal.
GEMINI_BUDGET_SECONDS = float(
    os.getenv("SIMULATION_GEMINI_BUDGET_SECONDS", "").strip() or 24.0
)
# Un 503 de Gemini es transitorio: se reintenta la misma key una vez tras una
# pausa corta antes de bajar al respaldo.
_GEMINI_SATURATION_BACKOFF_SECONDS = 1.5
_GEMINI_ATTEMPTS_PER_KEY = 2
# Techo de salida del turno. Medido el 2026-09-20 sobre el prompt real del
# simulacro academico: `completion_tokens` tipico 312-544, con cola que pasa los
# 700. En 700 el turno no tenia aire: al superarlo la API corta con
# `finish_reason=length`, el JSON llega partido a mitad de un string y
# `parse_simulation_turn` mata el turno. Reproducido: "Unterminated string
# starting at: line 7 column 21 (char 578)" en el tercer turno.
#
# Peor aun en Groq, que es el respaldo que de verdad contesta: `gpt-oss-120b`
# cobra el reasoning del MISMO `max_tokens` (ver groq_provider), y
# `effective_max_tokens` ya piso el minimo en 700 — o sea que el simulacro
# corria exactamente en el piso, con cero margen sobre los 544 medidos.
#
# 1600 deja ~3x el maximo observado. Subirlo NO estrangula la cadena: el
# timeout de socket se deriva de los tokens (`request_timeout_for`: 28 s con
# 700, 40 s con 1600) pero el intento se acota con `min(base_timeout,
# remaining)` y `remaining` lo fija `provider_chain` en 12 s, que ya era el
# limite efectivo con 700. El techo es un limite, no un objetivo: no alarga la
# respuesta ni gasta tokens de mas, solo compra lugar para que termine.
_MAX_OUTPUT_TOKENS = 1600

# Un intento de Gemini se lleva, como mucho, esta fracción de lo que queda del
# presupuesto. No se le da todo: un solo request colgado se comería el turno de
# las nueve claves que vienen detrás. No se le da menos que el piso: por debajo
# de eso ni vale la pena abrir el socket, el modelo no termina de escribir.
_GEMINI_REQUEST_SHARE = 0.5

# Piso DURO, puesto por el servidor y no por nosotros. Gemini rechaza cualquier
# deadline menor, y lo dice con todas las letras en el cuerpo del error:
#
#   400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Manually set
#   deadline 8s is too short. Minimum allowed deadline is 10s.', 'status':
#   'INVALID_ARGUMENT'}}
#
# Ese texto es la fuente del número. El fix anterior inventó un piso propio de
# 4 s y con los defaults de entonces (etapa de 16 s, mitad por intento) NINGÚN
# intento llegaba a los 10 s: el camino de Gemini quedó muerto al 100 % y el
# simulacro sólo seguía vivo porque Groq lo levantaba. 109 de esos 400 quedaron
# en `logs/errores.log` (deadlines de 4, 5, 6, 7 y 8 s).
_GEMINI_MIN_DEADLINE_SECONDS = 10.0
# Nombre histórico, que usan los llamadores. Ya no puede divergir del piso real.
_MIN_GEMINI_REQUEST_SECONDS = _GEMINI_MIN_DEADLINE_SECONDS


def gemini_request_timeout(remaining_seconds: float) -> float | None:
    """Socket timeout for ONE Gemini attempt, derived from the budget left.

    Esto existe porque faltaba la mitad del contrato que CLAUDE.md exige a todo
    proveedor: "acotado dos veces, timeout de socket por request y presupuesto
    total por llamada". Groq y NVIDIA lo cumplían; Gemini sólo miraba el reloj
    *entre* intentos, así que un request que se colgaba corría sin techo. El
    control volvía a los 15,9 s, el presupuesto de 40 s ya estaba consumido y
    la cadena de respaldo arrancaba muerta — el usuario veía literalmente
    "Groq: sin tiempo restante" y el simulacro se frenaba después de la primera
    pregunta.

    Derivado, pero POR ENCIMA de un piso duro del servidor. Esa segunda mitad
    es la que faltaba: derivar el timeout del presupuesto sin mirar el mínimo
    de Gemini producía deadlines de 4 a 8 s que la API rechaza de plano con un
    400, así que el arreglo "acotar el request" terminó siendo peor que el
    problema que arreglaba — no acotaba nada, mataba todo.

    Contrato, y no hay una tercera salida:

    - ``None``  -> con lo que queda no se puede pedir un deadline legal. El
      llamador NO debe llamar a Gemini: tiene que saltar al respaldo. Abrir el
      socket igual es un 400 garantizado que encima gasta el turno de una key.
    - ``float`` -> siempre en ``[_GEMINI_MIN_DEADLINE_SECONDS, remaining]``.
    """
    if remaining_seconds < _GEMINI_MIN_DEADLINE_SECONDS:
        return None
    return min(
        remaining_seconds,
        max(_GEMINI_MIN_DEADLINE_SECONDS, remaining_seconds * _GEMINI_REQUEST_SHARE),
    )


def is_configured() -> bool:
    from infrastructure.services import interview_simulation as _sim

    return _sim.gemini_keys.is_configured() or _sim.provider_chain.has_fallback_provider()


def _gemini_request(key: str, prompt: str, timeout_seconds: float) -> str:
    """One Gemini call, bounded. Isolated so the retry loop stays fakeable."""
    from google import genai
    from google.genai import types
    from infrastructure.services import interview_simulation as _sim

    # `HttpOptions.timeout` va en MILISEGUNDOS (google-genai 2.15.0). Pasarle
    # segundos deja un techo de 12 ms y todo falla al instante.
    client = _sim.gemini_keys.new_client(
        genai, types, key, int(timeout_seconds * 1000)
    )
    response = client.models.generate_content(
        model=_sim.DEFAULT_MODEL,
        contents=prompt,
        config={"temperature": 0.35, "max_output_tokens": _sim._MAX_OUTPUT_TOKENS},
    )
    text = getattr(response, "text", None)
    if not text:
        raise RuntimeError("Gemini devolvió una respuesta vacía")
    return text


def _generate_with_gemini(prompt: str, deadline: float) -> str | None:
    """Walk the key pool; return None when Gemini cannot answer in time.

    Antes se usaba ``pool.available()[0]`` y nada más: un 503 transitorio en la
    primera key mataba el turno entero aunque hubiera dos claves sanas detrás.
    Ahora la saturación se reintenta UNA vez sobre la misma key, cuota y auth
    la marcan agotada (no vuelve a probarse en esta sesión) y todo corre contra
    un deadline: los reintentos están acotados por diseño, un simulacro
    congelado es peor que un error reintentable.
    """
    from infrastructure.services import interview_simulation as _sim

    for key in _sim.gemini_keys.pool.available():
        for attempt in range(_GEMINI_ATTEMPTS_PER_KEY):
            remaining = deadline - _sim.time.monotonic()
            timeout = _sim.gemini_request_timeout(remaining)
            if timeout is None:
                # Se corta en el piso de la API, no en cero: por debajo de
                # `_GEMINI_MIN_DEADLINE_SECONDS` Gemini contesta 400 sin
                # mirar el prompt, así que el request no es "corto", es
                # imposible. Los segundos que quedan valen más en el respaldo.
                logger.warning(
                    "Simulacro: quedan %.1f s, menos del mínimo de %.0f s que "
                    "acepta Gemini; se salta al respaldo",
                    max(0.0, remaining),
                    _GEMINI_MIN_DEADLINE_SECONDS,
                )
                return None
            try:
                return _sim._gemini_request(key, prompt, timeout)
            except Exception as exc:
                kind = _sim.nvidia_provider.classify_error(exc)
                logger.warning(
                    "Interview simulator Gemini call failed (%s, %s): %s",
                    _sim.gemini_keys.pool.current_label(),
                    kind,
                    exc,
                )
                if _sim.nvidia_provider.is_client_request_error(exc):
                    # La petición estaba mal armada: es un bug nuestro, no un
                    # problema de la clave ni del endpoint. Va ANTES de la rama
                    # de cuota/auth justamente para que no pueda terminar
                    # quemando una key sana por un error de código.
                    #
                    # Y corta la etapa entera en vez de pasar a la clave
                    # siguiente: las otras nueve fallarían idéntico, porque lo
                    # que Gemini rechaza es el request. Ese `break` que seguía
                    # rotando costaba diez llamadas condenadas por turno, y cada
                    # una le robaba presupuesto a Groq y a NVIDIA.
                    logger.error(
                        "Simulacro: Gemini rechazó la petición (error de "
                        "cliente, no de la clave): %s",
                        exc,
                    )
                    return None
                if _sim.gemini_keys.pool.is_quota_error(exc) or kind in (
                    _sim.nvidia_provider.RATE_LIMIT,
                    _sim.nvidia_provider.AUTH,
                ):
                    # Cuota y auth no se arreglan reintentando: se quema la key.
                    _sim.gemini_keys.pool.mark_exhausted(key)
                    break
                is_last_attempt = attempt == _GEMINI_ATTEMPTS_PER_KEY - 1
                if (
                    kind == _sim.nvidia_provider.SATURATION
                    and not is_last_attempt
                    and deadline - _sim.time.monotonic() > _GEMINI_SATURATION_BACKOFF_SECONDS
                ):
                    _sim.time.sleep(_GEMINI_SATURATION_BACKOFF_SECONDS)
                    continue
                break
    return None


def generate_simulation_text(prompt: str, *, budget_seconds: float | None = None) -> str:
    """Generate one simulator turn: Gemini, luego Groq, luego NVIDIA.

    Misma cadena que el coach (``provider_chain``). El simulacro la salteaba y
    caía directo a NVIDIA, así que el día que el modelo NVIDIA por defecto
    llegó a su end of life el profesor IA quedaba mudo con Groq configurado.
    """
    from infrastructure.services import interview_simulation as _sim

    budget = budget_seconds if budget_seconds is not None else _sim.TOTAL_BUDGET_SECONDS
    started = _sim.time.monotonic()
    deadline = started + budget

    tried_gemini = bool(_sim.gemini_keys.pool.available())
    if tried_gemini:
        text = _sim._generate_with_gemini(
            prompt, min(deadline, started + min(_sim.GEMINI_BUDGET_SECONDS, budget))
        )
        if text:
            return text

    if not _sim.provider_chain.has_fallback_provider():
        if tried_gemini:
            raise RuntimeError(
                "Gemini no pudo responder el simulacro y no hay respaldo "
                "configurado (GROQ_API_KEY / NVIDIA_API_KEY en .env)"
            )
        raise RuntimeError("No hay un proveedor de IA disponible para el simulacro")
    return _sim.provider_chain.generate_with_fallback(
        prompt, max_tokens=_sim._MAX_OUTPUT_TOKENS, deadline=deadline
    )
