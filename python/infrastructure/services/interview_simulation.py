"""Adaptive interviewer simulation independent from system-audio capture."""

from __future__ import annotations

import time

from infrastructure.services import gemini_keys, nvidia_provider, provider_chain
from infrastructure.services.simulation.parsing import (
    VALID_ACTIONS,
    SimulationOutputError,
    SimulationTurn,
    _close_truncated_json,
    _text_list,
    parse_hint,
    parse_simulation_turn,
)
from infrastructure.services.simulation.providers import (
    DEFAULT_MODEL,
    GEMINI_BUDGET_SECONDS,
    TOTAL_BUDGET_SECONDS,
    _GEMINI_ATTEMPTS_PER_KEY,
    _GEMINI_MIN_DEADLINE_SECONDS,
    _GEMINI_REQUEST_SHARE,
    _GEMINI_SATURATION_BACKOFF_SECONDS,
    _MAX_OUTPUT_TOKENS,
    _MIN_GEMINI_REQUEST_SECONDS,
    _gemini_request,
    _generate_with_gemini,
    gemini_request_timeout,
    generate_simulation_text,
    is_configured,
)
from infrastructure.services.simulation.session import (
    _RETRY_INSTRUCTION,
    _SPANISH_STYLE_LINE,
    _TURN_ATTEMPTS,
    InterviewSimulationSession,
)

__all__ = [
    "DEFAULT_MODEL",
    "GEMINI_BUDGET_SECONDS",
    "InterviewSimulationSession",
    "SimulationOutputError",
    "SimulationTurn",
    "TOTAL_BUDGET_SECONDS",
    "VALID_ACTIONS",
    "_GEMINI_ATTEMPTS_PER_KEY",
    "_GEMINI_MIN_DEADLINE_SECONDS",
    "_GEMINI_REQUEST_SHARE",
    "_GEMINI_SATURATION_BACKOFF_SECONDS",
    "_MAX_OUTPUT_TOKENS",
    "_MIN_GEMINI_REQUEST_SECONDS",
    "_RETRY_INSTRUCTION",
    "_SPANISH_STYLE_LINE",
    "_TURN_ATTEMPTS",
    "_close_truncated_json",
    "_gemini_request",
    "_generate_with_gemini",
    "_text_list",
    "gemini_keys",
    "gemini_request_timeout",
    "generate_simulation_text",
    "is_configured",
    "nvidia_provider",
    "parse_hint",
    "parse_simulation_turn",
    "provider_chain",
    "time",
]
