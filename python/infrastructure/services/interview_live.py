"""Gemini Live interview coach — realtime system-audio assist facade.

Re-exports the public API and runtime configuration used by the UI, voice
engines, and tests while delegating implementation to ``live_interview``.
"""

from __future__ import annotations

import os
import time

from infrastructure.services import (
    coach_runtime,
    gemini_keys,
    latency_log,
    nvidia_provider,
    rust_voice_engine,
)
from infrastructure.services.live_interview.coach import (
    _stream_coach,
    _stream_coach_impl,
    coach_assist,
)
from infrastructure.services.live_interview.models import (
    ANSWER_LANGS,
    CoachUnavailable,
    DEFAULT_ANSWER_LANG,
    DEFAULT_ASSIST_MODE,
    InterviewAssist,
    InterviewLiveError,
    ORAL_ASSIST_MODES,
    QuestionInterpretation,
    _LONG_FORM_MODES,
    resolve_answer_lang,
)
from infrastructure.services.live_interview.parsing import (
    _clean_spoken,
    _format_examples,
    _has_required_answers,
    parse_assist,
    parse_assist_lines,
    parse_assist_text,
)
from infrastructure.services.live_interview.prompts import (
    _COACH_HISTORY_TURNS,
    _COACH_PROMPT,
    _DEFAULT_RESPONSE_RULES,
    _EXAM_RESPONSE_RULES,
    _EXAMPLE_RULES,
    _INTENT_RULES,
    _LIVE_SYSTEM,
    _MAX_CONTEXT_CHARS,
    _MODE_INSTRUCTIONS,
    _ORAL_STYLE_BY_LANGUAGE,
    _PLAIN_LANGUAGE_RULES,
    _PRACTICE_RESPONSE_RULES,
    _RESOLVER_RESPONSE_RULES,
    _select_context,
    _truncate_context,
    intent_rule,
)
from infrastructure.services.live_interview.providers import (
    _coach_config,
    _fallback_assist,
    _fallback_partial,
    _fallback_providers,
    _generate_nvidia_assist,
    _get_client,
    _is_permanent_model_error,
    _nvidia_token_budget,
    _provider_reason,
    _rejects_thinking_budget,
    _session_status,
    has_fallback_provider,
    is_configured,
)
from infrastructure.services.live_interview.question_detection import (
    _FEEDBACK_CONTEXT,
    _canonical_question,
    _infer_question_intent,
    _looks_like_unsupported_definition,
    extract_question_candidate,
    float32_to_pcm16,
    interpret_question_candidate,
    looks_actionable_question,
    looks_complete_question,
    merge_transcript_delta,
)
from infrastructure.services.live_interview.session import InterviewLiveSession

LIVE_MODELS = [
    os.getenv("GEMINI_LIVE_MODEL", "").strip() or "gemini-3.1-flash-live-preview",
    "gemini-2.5-flash-native-audio-latest",
    "gemini-2.5-flash-native-audio-preview-12-2025",
    "gemini-2.5-flash-native-audio-preview-09-2025",
]


def _coach_model_candidates() -> list[str]:
    """Keep the healthy default available alongside environment overrides."""
    return coach_runtime.filter_coach_models(gemini_keys.usable_models([
        os.getenv("GEMINI_COACH_MODEL", "").strip(),
        "gemini-3.1-flash-lite",
        "gemini-3.5-flash-lite",
        os.getenv("GEMINI_MODEL", "").strip(),
        "gemini-3.6-flash",
    ]))


COACH_MODELS = _coach_model_candidates()
_COACH_SKIPS_GEMINI = os.getenv("COACH_PROVIDER", "").strip().lower() == "deepseek"
COACH_GEMINI_BUDGET_SECONDS = float(
    os.getenv("COACH_GEMINI_BUDGET_SECONDS", "").strip() or 20.0
)
_COACH_MIN_REQUEST_SECONDS = 10.0
_COACH_REQUEST_TIMEOUT_SECONDS = 20.0

_client_cache: dict[str, object] = {}
_broken_models: set[str] = set()
_no_thinking_models: set[str] = set()

__all__ = [
    "ANSWER_LANGS",
    "COACH_GEMINI_BUDGET_SECONDS",
    "COACH_MODELS",
    "CoachUnavailable",
    "DEFAULT_ANSWER_LANG",
    "DEFAULT_ASSIST_MODE",
    "InterviewAssist",
    "InterviewLiveError",
    "InterviewLiveSession",
    "LIVE_MODELS",
    "ORAL_ASSIST_MODES",
    "QuestionInterpretation",
    "_COACH_HISTORY_TURNS",
    "_COACH_MIN_REQUEST_SECONDS",
    "_COACH_PROMPT",
    "_COACH_REQUEST_TIMEOUT_SECONDS",
    "_COACH_SKIPS_GEMINI",
    "_DEFAULT_RESPONSE_RULES",
    "_EXAM_RESPONSE_RULES",
    "_EXAMPLE_RULES",
    "_FEEDBACK_CONTEXT",
    "_INTENT_RULES",
    "_LIVE_SYSTEM",
    "_LONG_FORM_MODES",
    "_MAX_CONTEXT_CHARS",
    "_MODE_INSTRUCTIONS",
    "_ORAL_STYLE_BY_LANGUAGE",
    "_PLAIN_LANGUAGE_RULES",
    "_PRACTICE_RESPONSE_RULES",
    "_RESOLVER_RESPONSE_RULES",
    "_broken_models",
    "_canonical_question",
    "_clean_spoken",
    "_client_cache",
    "_coach_config",
    "_coach_model_candidates",
    "_fallback_assist",
    "_fallback_partial",
    "_fallback_providers",
    "_format_examples",
    "_generate_nvidia_assist",
    "_get_client",
    "_has_required_answers",
    "_infer_question_intent",
    "_is_permanent_model_error",
    "_looks_like_unsupported_definition",
    "_no_thinking_models",
    "_nvidia_token_budget",
    "_provider_reason",
    "_rejects_thinking_budget",
    "_select_context",
    "_session_status",
    "_stream_coach",
    "_stream_coach_impl",
    "_truncate_context",
    "coach_assist",
    "coach_runtime",
    "extract_question_candidate",
    "float32_to_pcm16",
    "gemini_keys",
    "has_fallback_provider",
    "intent_rule",
    "interpret_question_candidate",
    "is_configured",
    "latency_log",
    "looks_actionable_question",
    "looks_complete_question",
    "merge_transcript_delta",
    "nvidia_provider",
    "parse_assist",
    "parse_assist_lines",
    "parse_assist_text",
    "resolve_answer_lang",
    "rust_voice_engine",
    "time",
]
