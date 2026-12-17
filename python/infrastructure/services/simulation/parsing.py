"""Simulation turn dataclass, JSON truncation recovery, and response parsing."""

from __future__ import annotations

import json
from dataclasses import dataclass

from config import logger

VALID_ACTIONS = {"follow_up", "next_topic", "finish"}


class SimulationOutputError(ValueError):
    """Raised when a provider violates the simulator JSON contract."""


@dataclass(frozen=True)
class SimulationTurn:
    action: str
    question: str
    feedback: str
    strengths: tuple[str, ...]
    improvements: tuple[str, ...]
    example_answer: str = ""


def _text_list(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(str(item).strip() for item in value if str(item).strip())[:4]


def _close_truncated_json(text: str) -> dict | None:
    """Rescatar el objeto más grande que quedó completo antes del corte.

    Una respuesta cortada por ``finish_reason=length`` no es basura: es JSON
    válido hasta el byte donde el modelo se quedó sin techo. Tirar el turno
    entero por el último campo incompleto es desperdiciar una pregunta y una
    devolución que ya están escritas — y en el simulacro eso se ve como
    "arranca bien y después se queda".

    Se corta en la última frontera segura (una coma o un cierre fuera de
    string), se descartan los contenedores que quedaron abiertos y se cierran.
    Devuelve ``None`` cuando no hay nada rescatable: el que llama decide, acá no
    se inventa contenido.

    Deliberado: el miembro incompleto se **descarta**, no se cierra la comilla.
    Media ``example_answer`` presentada como respuesta modelo completa es peor
    que ninguna — el alumno no tiene cómo saber que le falta el final.
    """
    stack: list[str] = []
    in_string = False
    escaped = False
    cut: tuple[int, tuple[str, ...]] | None = None
    for index, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            stack.append("}" if char == "{" else "]")
        elif char in "}]":
            if not stack:
                return None
            stack.pop()
            # Un contenedor cerrado también es frontera: todo lo anterior cerró.
            cut = (index + 1, tuple(stack))
        elif char == ",":
            cut = (index, tuple(stack))
    if cut is None or not stack:
        # Sin frontera no hay nada completo que rescatar, y con la pila vacía el
        # texto estaba balanceado: si igual no parsea, el problema no es el
        # corte y taparlo acá escondería un contrato roto de verdad.
        return None
    end, still_open = cut
    candidate = text[:end].rstrip().rstrip(",") + "".join(reversed(still_open))
    try:
        payload = json.loads(candidate)
    except (TypeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def parse_simulation_turn(raw: str) -> SimulationTurn:
    """Parse and validate the provider's structured turn."""
    from infrastructure.services import interview_simulation as _sim

    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.removeprefix("```json").removeprefix("```")
        text = text.removesuffix("```").strip()
    try:
        payload = json.loads(text)
    except (TypeError, json.JSONDecodeError) as exc:
        payload = _sim._close_truncated_json(text)
        if payload is None:
            raise SimulationOutputError(
                "The interview simulator returned invalid JSON"
            ) from exc
        logger.warning(
            "Simulacro: respuesta truncada (%d caracteres), se recuperó el "
            "turno parcial: %s",
            len(text),
            exc,
        )
    if not isinstance(payload, dict):
        raise SimulationOutputError("The interview simulator response must be an object")
    action = str(payload.get("action", "")).strip()
    if action not in VALID_ACTIONS:
        raise SimulationOutputError(f"Invalid simulator action: {action or '(empty)'}")
    question = str(payload.get("question", "")).strip()
    if action != "finish" and not question:
        raise SimulationOutputError("A continuing turn requires a question")
    return SimulationTurn(
        action=action,
        question=question,
        feedback=str(payload.get("feedback", "")).strip(),
        strengths=_text_list(payload.get("strengths")),
        improvements=_text_list(payload.get("improvements")),
        example_answer=str(payload.get("example_answer", "")).strip(),
    )


def parse_hint(raw: str) -> str:
    text = (raw or "").strip().removeprefix("```json").removeprefix("```")
    text = text.removesuffix("```").strip()
    try:
        payload = json.loads(text)
        hint = str(payload.get("hint", "")).strip() if isinstance(payload, dict) else ""
    except (TypeError, json.JSONDecodeError) as exc:
        raise SimulationOutputError("The simulator returned an invalid hint") from exc
    if not hint:
        raise SimulationOutputError("The simulator returned an empty hint")
    return hint
