"""State machine and prompt builder for adaptive interview and academic simulations."""

from __future__ import annotations

import inspect
import re
from dataclasses import replace
from typing import Callable

from config import logger
from infrastructure.services.oral_style import SPANISH_ORAL_STYLE
from infrastructure.services.simulation.parsing import (
    SimulationOutputError,
    SimulationTurn,
    parse_hint,
    parse_simulation_turn,
)
from infrastructure.services.simulation.providers import generate_simulation_text

_SPANISH_STYLE_LINE = "\n" + SPANISH_ORAL_STYLE

# Un modelo no determinista devuelve salida malformada cada tanto: es esperable,
# no excepcional. Subir el techo baja la frecuencia, NO elimina el caso, así que
# el turno se reintenta una vez más. Dos intentos y no más: cada uno es una
# llamada real que se cobra de la cuota del usuario, y con el rescate del JSON
# truncado delante, llegar acá ya significa dos respuestas rotas seguidas.
_TURN_ATTEMPTS = 2
_RETRY_INSTRUCTION = (
    "Your previous reply was not valid JSON: it was cut off before the closing "
    "brace. Answer again with ONE compact JSON object, no code fence, no line "
    "breaks inside strings, and keep feedback and example_answer under 40 words "
    "each."
)


class InterviewSimulationSession:
    """Small state machine for proactive questions and reactive follow-ups."""

    def __init__(
        self,
        context: str,
        generate: Callable[[str], str] = generate_simulation_text,
        max_questions: int = 6,
        answer_lang: str = "es",
        simulation_type: str = "interview",
    ) -> None:
        self.context = (context or "").strip() or "General job interview"
        self.generate = generate
        self.max_questions = max(1, min(int(max_questions), 12))
        self.answer_lang = answer_lang if answer_lang in {"es", "en"} else "es"
        self.simulation_type = (
            simulation_type if simulation_type in {"interview", "academic"} else "interview"
        )
        self.state = "ready"
        self.question_count = 0
        self._history: list[tuple[str, str]] = []
        self._turns: list[SimulationTurn] = []

    def start(self) -> SimulationTurn:
        if self.state != "ready":
            raise RuntimeError("The simulation has already started")
        turn = self._request_turn(answer="")
        if turn.action == "finish":
            raise SimulationOutputError("The first turn must contain a question")
        self.question_count = 1
        self.state = "waiting_answer"
        self._history.append(("INTERVIEWER", turn.question))
        self._turns.append(turn)
        return turn

    def submit_answer(self, answer: str) -> SimulationTurn:
        if self.state != "waiting_answer":
            raise RuntimeError("The simulation is not waiting for an answer")
        clean = (answer or "").strip()
        if not clean:
            raise ValueError("La respuesta no puede estar vacía")
        self.state = "evaluating"
        mark = len(self._history)
        self._history.append(("CANDIDATE", clean))
        try:
            turn = self._request_turn(answer=clean)
            if turn.action != "finish" and self._was_asked(turn.question):
                turn = self._request_turn(answer=clean, avoid_question=turn.question)
                if turn.action != "finish" and self._was_asked(turn.question):
                    turn = replace(turn, action="finish", question="")
        except Exception:
            # Un turno fallido NO puede dejar la sesión trabada. Sin esto el
            # estado quedaba en "evaluating" para siempre: la UI reactivaba los
            # botones (``_simulation_failed``) y el siguiente click moría con
            # "The simulation is not waiting for an answer". Ese era el
            # simulacro muerto de verdad, no el JSON roto.
            #
            # La respuesta del alumno también se saca: el reintento la vuelve a
            # mandar, y dos CANDIDATE iguales en ``_history`` le enseñan al
            # modelo que el alumno se repitió.
            del self._history[mark:]
            self.state = "waiting_answer"
            raise
        if self.question_count >= self.max_questions:
            turn = replace(turn, action="finish", question="")
        if turn.action == "finish":
            self.state = "completed"
        else:
            self.question_count += 1
            self.state = "waiting_answer"
            self._history.append(("INTERVIEWER", turn.question))
        self._turns.append(turn)
        return turn

    def hint(self) -> str:
        if self.state != "waiting_answer":
            raise RuntimeError("The simulation is not waiting for an answer")
        current = next(
            (text for role, text in reversed(self._history) if role == "INTERVIEWER"),
            "",
        )
        language = "Spanish" if self.answer_lang == "es" else "English"
        style = _SPANISH_STYLE_LINE if self.answer_lang == "es" else ""
        prompt = f"""You are an oral exam professor. Give one short conceptual hint in {language}.{style}
Do not state the answer and do not ask another question.
Study material:
{self.context}
Current question: {current}
Return only valid JSON: {{"hint":""}}"""
        return parse_hint(self.generate(prompt))

    def skip_mastered_question(self) -> SimulationTurn:
        """Advance without inventing or grading a candidate answer."""
        if self.state != "waiting_answer":
            raise RuntimeError("The simulation is not waiting for an answer")
        current = next(
            (text for role, text in reversed(self._history) if role == "INTERVIEWER"),
            "",
        )
        self.state = "evaluating"
        try:
            turn = self._request_turn(answer="", avoid_question=current)
        except Exception:
            # Mismo contrato que ``submit_answer``: saltear una pregunta y que
            # falle el proveedor deja la sesión donde estaba, reintentable.
            self.state = "waiting_answer"
            raise
        if turn.action != "finish" and self._was_asked(turn.question):
            turn = replace(turn, action="finish", question="")
        if self.question_count >= self.max_questions:
            turn = replace(turn, action="finish", question="")
        if turn.action == "finish":
            self.state = "completed"
        else:
            self.question_count += 1
            self.state = "waiting_answer"
            self._history.append(("INTERVIEWER", turn.question))
        self._turns.append(turn)
        return turn

    @staticmethod
    def _question_key(question: str) -> str:
        return " ".join(re.findall(r"[a-z0-9]+", question.casefold()))

    def _was_asked(self, question: str) -> bool:
        key = self._question_key(question)
        return bool(key) and any(
            role == "INTERVIEWER" and self._question_key(text) == key
            for role, text in self._history
        )

    def finish(self) -> str:
        self.state = "completed"
        return self._build_report()

    def report(self) -> str:
        return self._build_report()

    def _build_report(self) -> str:
        strengths = self._unique_items("strengths")
        improvements = self._unique_items("improvements")
        lines = ["Simulacro finalizado."]
        if strengths:
            lines.append("Fortalezas: " + "; ".join(strengths))
        if improvements:
            lines.append("Para mejorar: " + "; ".join(improvements))
            lines.append("Recomendación: practicá otra respuesta enfocándote en " + improvements[0] + ".")
        if not strengths and not improvements:
            lines.append("Completá al menos una respuesta para recibir una devolución.")
        return "\n".join(lines)

    def _unique_items(self, field: str) -> list[str]:
        result: list[str] = []
        for turn in self._turns:
            for item in getattr(turn, field):
                if item not in result:
                    result.append(item)
        return result[:6]

    def _request_turn(self, answer: str, avoid_question: str = "") -> SimulationTurn:
        history = "\n".join(f"{role}: {text}" for role, text in self._history[-10:])
        language = "Spanish" if self.answer_lang == "es" else "English"
        style = _SPANISH_STYLE_LINE if self.answer_lang == "es" else ""
        stage = "Ask the opening question" if not answer else "Evaluate the answer and choose the next action"
        role = (
            "You are an oral exam professor conducting academic practice. "
            "Ask only about the supplied study material, evaluate conceptual correctness, "
            "and identify omissions or confusion."
            if self.simulation_type == "academic"
            else "You conduct a realistic job interview simulation. "
            "Cover relevant competencies and professional experience."
        )
        participant = "student" if self.simulation_type == "academic" else "candidate"
        normalized_answer = answer.casefold()
        needs_teaching = self.simulation_type == "academic" and any(
            marker in normalized_answer
            for marker in ("no lo sé", "no lo se", "explicame", "explain")
        )
        teaching_instruction = (
            "The student explicitly does not know. Teach the concept clearly in feedback, "
            "provide a concrete example_answer, and ask one easier follow-up question to "
            "check understanding. Do not shame or merely mark the answer incorrect."
            if needs_teaching
            else ""
        )
        prompt = f"""{role}
Be proactive: cover relevant topics and advance the simulation.
Be reactive: use the {participant}'s actual answer to decide whether to follow up, change topic, or finish.
Ask exactly one concise question at a time in {language}. Do not repeat covered questions.{style}

Context and study material:
{self.context}

Recent conversation:
{history or '(no turns yet)'}

Task: {stage}.
{teaching_instruction}
{f'The proposed question was already asked: {avoid_question!r}. Generate a different question.' if avoid_question else ''}
Return only valid JSON with this exact shape:
{{"action":"follow_up|next_topic|finish","question":"", "feedback":"brief private feedback", "strengths":[""], "improvements":[""], "example_answer":""}}
After evaluating an answer, example_answer must show one concise improved answer grounded in the supplied material and written in {language}.
For the opening turn use next_topic, leave feedback lists and example_answer empty, and ask a question.
Use finish only when the interview has enough evidence. A finish response must have an empty question.
"""
        return self._generate_turn(prompt)

    def _generate_turn(self, prompt: str) -> SimulationTurn:
        """Pedir un turno válido, con un reintento acotado.

        ``_was_asked`` ya reintentaba cuando el modelo repetía la pregunta, pero
        no cuando el JSON venía roto: cualquier ``SimulationOutputError`` subía
        hasta la UI y terminaba el simulacro. El reintento no toca
        ``_history``, así que no puede duplicar la pregunta, y la deduplicación
        de ``submit_answer`` corre igual sobre lo que devuelva.

        El techo de tiempo es el mismo presupuesto que ya existe: si el primer
        intento se comió los 40 s no hay segundo, porque un usuario mirando la
        pantalla prefiere un error reintentable a una ventana congelada. En la
        práctica el caso que importa es rápido — llegar acá significa que un
        proveedor SÍ contestó, mal pero en 1,3 s.
        """
        from infrastructure.services import interview_simulation as _sim

        started = _sim.time.monotonic()
        last_exc: SimulationOutputError | None = None
        remaining = _sim.TOTAL_BUDGET_SECONDS
        for attempt in range(_sim._TURN_ATTEMPTS):
            text = prompt
            if attempt:
                text = prompt + "\n" + _sim._RETRY_INSTRUCTION
            try:
                if attempt:
                    # self.generate is generate_simulation_text: called without
                    # budget_seconds it opens a BRAND NEW 40 s Gemini+fallback
                    # window. A slow invalid answer then chained two full windows
                    # and froze the simulator well past the documented ceiling.
                    # The retry spends only what is left (CLAUDE.md: every
                    # provider is bounded twice).
                    raw = self._generate_bounded(text, remaining)
                else:
                    raw = self.generate(text)
                return parse_simulation_turn(raw)
            except SimulationOutputError as exc:
                last_exc = exc
                logger.warning(
                    "Simulacro: turno inválido (intento %d de %d): %s",
                    attempt + 1,
                    _sim._TURN_ATTEMPTS,
                    exc,
                )
                remaining = _sim.TOTAL_BUDGET_SECONDS - (_sim.time.monotonic() - started)
                if remaining <= 0:
                    logger.warning(
                        "Simulacro: sin presupuesto para reintentar el turno"
                    )
                    break
        raise last_exc  # type: ignore[misc]

    def _generate_bounded(self, prompt: str, budget_seconds: float) -> str:
        """Call ``self.generate`` with a budget when it accepts one.

        Injected single-argument callables (tests, adapters) keep working:
        they simply get the prompt, as before.
        """
        try:
            params = inspect.signature(self.generate).parameters
        except (TypeError, ValueError):
            params = {}
        accepts_budget = "budget_seconds" in params or any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
        if accepts_budget:
            return self.generate(prompt, budget_seconds=budget_seconds)
        return self.generate(prompt)
