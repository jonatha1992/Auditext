from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from infrastructure.services import interview_live as live
from infrastructure.services.resolver_material import ResolverMaterial

ML_MATERIAL = (
    "Guía de aprendizaje automático: clasificación binaria, F1 score, "
    "matriz de confusión, retropropagación y sobreajuste."
)


class TestSpokenMLQuestionRecovery(unittest.TestCase):
    def test_recovers_f1_score_literal_and_compound_variants(self):
        cases = (
            (
                "qué es el ese uno escort",
                ML_MATERIAL,
                "¿qué es el F1 score?",
            ),
            (
                "qué es la puntuación efe uno en clasificación",
                "",
                "¿qué es el F1 score en clasificación?",
            ),
            (
                "en clasificación binaria que es el efe uno escolar y cómo se relaciona con precisión y recae en una sola frase",
                "",
                "¿en clasificación binaria que es el F1 score y cómo se relaciona con precisión y recall en una sola frase?",
            ),
            (
                "en clasificación binaria, qué es el F1 score y cómo se relaciona con precisión y recall, en una sola frase",
                "",
                "¿en clasificación binaria, qué es el F1 score y cómo se relaciona con precisión y recall, en una sola frase?",
            ),
        )
        for spoken, material, expected in cases:
            with self.subTest(spoken=spoken):
                result = live.interpret_question_candidate(spoken, material=material)
                self.assertEqual(result.question, expected)
                self.assertIn("f1_score", result.reasons)
                self.assertGreaterEqual(result.confidence, 0.85)

    def test_recovers_f1_score_from_resolver_material_without_sqlite(self):
        material = ResolverMaterial(index=Path("nonexistent.sqlite3"), fallback=ML_MATERIAL)
        result = live.interpret_question_candidate("qué es el ese uno escort", material=material)
        self.assertEqual(result.question, "¿qué es el F1 score?")

    def test_recovers_unambiguous_spanish_ml_compound_splits(self):
        retro = live.interpret_question_candidate(
            "que calcula la retro propagación al entrenar una red neuronal"
        )
        self.assertEqual(
            retro.question,
            "¿que calcula la retropropagación al entrenar una red neuronal?",
        )
        self.assertIn("retropropagacion", retro.reasons)

        sobre = live.interpret_question_candidate(
            "qué es el sobre ajuste y cómo afecta al modelo con datos nuevos"
        )
        self.assertEqual(
            sobre.question,
            "¿qué es el sobreajuste y cómo afecta al modelo con datos nuevos?",
        )
        self.assertIn("sobreajuste", sobre.reasons)

    def test_negative_and_ambiguous_controls_stay_untouched(self):
        preserved = (
            ("qué es la dice uno en el campeonato de automovilismo", "¿qué es la dice uno en el campeonato de automovilismo?"),
            ("cuál fue el escort del partido de fútbol", "¿cuál fue el escort del partido de fútbol?"),
            ("qué es ese uno", "¿qué es ese uno?"),
            ("cómo hago un gradiente de color en una diapositiva", "¿cómo hago un gradiente de color en una diapositiva?"),
            ("qué opinás sobre ajuste salarial en este trimestre", "¿qué opinás sobre ajuste salarial en este trimestre?"),
        )
        for spoken, expected in preserved:
            with self.subTest(spoken=spoken):
                result = live.interpret_question_candidate(spoken, material=ML_MATERIAL)
                self.assertEqual(result.question, expected)
                self.assertNotIn("f1_score", result.reasons)
                self.assertNotIn("sobreajuste", result.reasons)

        # Without ML material, corrupted 'ese uno escort' must NOT invent F1 score.
        no_ctx = live.interpret_question_candidate("qué es el ese uno escort", material="")
        self.assertEqual(no_ctx.question, "¿qué es el ese uno escort?")
        self.assertNotIn("f1_score", no_ctx.reasons)

        # Non-question chatter remains rejected.
        chatter = live.interpret_question_candidate(
            "hoy vimos la matriz de confusión durante la clase de clasificación",
            material=ML_MATERIAL,
        )
        self.assertEqual(chatter.question, "")

    def test_recovers_clipped_hyperparameter_question_with_both_requests(self):
        for spoken in (
            "e es un hiper parámetro dame dos ejemplos",
            "E es un hiper parametro. Dame dos ejemplos.",
        ):
            with self.subTest(spoken=spoken):
                result = live.interpret_question_candidate(spoken)
                self.assertEqual(result.question, "¿qué es un hiperparámetro dame dos ejemplos?")
                self.assertEqual(result.intent, "define")
                self.assertIn("hiperparametro", result.reasons)

    def test_clean_hyperparameter_question_still_goes_through_unchanged(self):
        spoken = "qué es un hiperparámetro dame dos ejemplos"
        result = live.interpret_question_candidate(spoken)
        self.assertEqual(result.question, f"¿{spoken}?")
        self.assertEqual(result.normalized, spoken)

    def test_hyperparameter_recovery_leaves_ambiguous_fragments_untouched(self):
        for spoken in (
            "e es un hiper parámetro",
            "e es un hiper parámetro dame dos",
            "dame dos ejemplos",
            "lambda es un hiper parámetro dame dos ejemplos",
            "en la fórmula e es un hiper parámetro dame dos ejemplos",
            "e es un parámetro dame dos ejemplos",
        ):
            with self.subTest(spoken=spoken):
                result = live.interpret_question_candidate(spoken, material=ML_MATERIAL)
                self.assertEqual(result.question, "")
                self.assertEqual(result.normalized, spoken)

    def test_resolver_dispatches_hyperparameter_question_once_per_turn(self):
        expected = "¿qué es un hiperparámetro dame dos ejemplos?"

        async def run_turn(fragments):
            detections = []
            session = live.InterviewLiveSession(
                "", lambda _: None, detections.append, lambda _: None, mode="resolver",
            )
            session._api_key = "test-key"
            answer = live.InterviewAssist(expected, [], provider="test")
            with patch.object(live, "coach_assist", return_value=answer) as coach:
                for fragment in fragments:
                    session._utterance_buf = fragment
                    session._last_transcript_ts = asyncio.get_running_loop().time()
                    session._flush_utterance()
                    if session._coach_task:
                        await session._coach_task
                self.assertEqual(coach.call_count, 1)
                self.assertEqual(coach.call_args.args[1], expected)
            self.assertEqual([event.pregunta_es for event in detections if event.partial], [
                f"Pregunta interpretada: {expected}",
            ])
            self.assertIs(detections[-1], answer)

        for fragments in (
            ("e es un hiper parámetro dame dos ejemplos",),
            ("e es un hiper parámetro", "dame dos ejemplos"),
            ("e es un hiper parámetro.", "Dame dos ejemplos."),
        ):
            with self.subTest(fragments=fragments):
                asyncio.run(run_turn(fragments))

    def test_recovers_embedded_questions_and_commands_after_oral_leads(self):
        cases = (
            ("arranquemos que son los hiperparámetros", "que son los hiperparámetros", "define"),
            ("bueno vamos con la primera como funciona la bisección", "como funciona la bisección", "explain"),
            ("dame en una sola frase para que sirve la validación cruzada",
             "en una sola frase, para que sirve la validación cruzada", "explain"),
            ("dale explicame la diferencia entre precisión y recall",
             "explicame la diferencia entre precisión y recall", "compare"),
            ("empecemos defini el gradiente sin tecnicismos", "defini el gradiente sin tecnicismos", "define"),
            ("Sin tecnicismos, ¿qué es la entropía?", "Sin tecnicismos, qué es la entropía", "define"),
        )
        for spoken, expected, intent in cases:
            with self.subTest(spoken=spoken):
                result = live.interpret_question_candidate(spoken)
                self.assertEqual(result.question, f"¿{expected}?")
                self.assertEqual(result.intent, intent)
                self.assertIn("pregunta_tras_preambulo", result.reasons)

    def test_embedded_definition_is_not_recovered_inside_a_statement(self):
        for spoken in (
            "te cuento lo que es el descenso del gradiente",
            "dame el ejemplo que es más fácil de explicar",
            "arrancamos con el algoritmo que es un método conocido",
            "en una frase te digo que es un método iterativo",
            "arrancamos en una frase que es el",
        ):
            with self.subTest(spoken=spoken):
                self.assertEqual(live.interpret_question_candidate(spoken).question, "")

    def test_examen_oral_dispatches_embedded_gradient_question_once(self):
        spoken = "dane arrancamos en una frase que es el descenso del gradiente sin tecnicismos como para el oral"
        expected = "¿en una frase, que es el descenso del gradiente sin tecnicismos como para el oral?"
        discarded = (
            "querido clásica la casi del cincuenta y seis ya sabes la ciencia y hacer máquinas inteligentes pero para darle piso la r",
            "claro te la dejo redondito mira es un método para que el modelos equivoqué cada vez menos ajusta sus parámetros de a poq",
        )

        async def run_turns(prior_turns):
            detections = []
            session = live.InterviewLiveSession(
                "", lambda _: None, detections.append, lambda _: None, mode="examen_oral",
            )
            session._api_key = "test-key"
            answer = live.InterviewAssist("Ajusta el modelo de a poco.", [], provider="test")
            with patch.object(live, "coach_assist", return_value=answer) as coach:
                for fragment in prior_turns:
                    session._utterance_buf = fragment
                    session._last_transcript_ts = asyncio.get_running_loop().time()
                    session._flush_utterance()
                    self.assertIsNone(session._coach_task)
                    self.assertEqual(detections, [])
                session._utterance_buf = spoken
                session._last_transcript_ts = asyncio.get_running_loop().time()
                session._flush_utterance()
                if session._coach_task:
                    await session._coach_task
                session._flush_utterance()
                coach.assert_called_once()
                self.assertEqual(coach.call_args.args[1], expected)
            self.assertEqual([event.pregunta_es for event in detections if event.partial], [
                f"Pregunta interpretada: {expected}",
            ])
            self.assertIs(detections[-1], answer)

        for prior_turns in ((), discarded):
            with self.subTest(prior_statements=bool(prior_turns)):
                asyncio.run(run_turns(prior_turns))

    def test_examen_oral_sends_noisy_question_once_and_preserves_format(self):
        spoken = ("dale dale parcial primera de esas sección que es un entorno determinista y uno "
                  "esto castigo una frase con un ejemplo")
        expected = "¿que es un entorno determinista y uno esto castigo una frase con un ejemplo?"

        async def replay():
            events = []
            session = live.InterviewLiveSession("", lambda _: None, events.append, lambda _: None, mode="examen_oral")
            session._api_key = "test-key"
            with patch.object(live, "coach_assist", return_value=live.InterviewAssist("Respuesta", [])) as coach:
                for turn in ("claro exacto", "bien", "dale", "eso dale paramos acá",
                             "sí es un método de búsqueda querés dejarlo ahí", spoken):
                    session._utterance_buf = turn
                    session._last_transcript_ts = asyncio.get_running_loop().time()
                    session._flush_utterance()
                    if session._coach_task:
                        await session._coach_task
                session._flush_utterance()
                coach.assert_called_once()
                self.assertEqual(coach.call_args.args[1], expected)
            self.assertEqual([event.pregunta_es for event in events if event.partial], [
                f"Pregunta interpretada: {expected}",
            ])

        asyncio.run(replay())

    def test_permissive_oral_signals_and_terminal_selection(self):
        cases = (
            ("estamos con el parcial que es la poda ya cubrimos eso cual de las dos ramas descartás",
             "cual de las dos ramas descartás"),
            ("estamos con el parcial que es la poda y como afecta al árbol",
             "que es la poda y como afecta al árbol"),
            ("claro la pregunta es si conviene conservar la rama izquierda o",
             "la pregunta es si conviene conservar la rama izquierda o"),
            ("hiper parámetro dame dos ejemplos", "hiper parámetro dame dos ejemplos"),
            ("dale la entropía con un ejemplo", "dale la entropía con un ejemplo"),
            ("sigamos con el parcial un ejemplo de un agente reactivo", "un ejemplo de un agente reactivo"),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                result = live.interpret_question_candidate(raw, permissive=True)
                self.assertEqual(result.question, f"¿{expected}?")
        for signal in ("que son", "cual es", "como afecta", "por que cambia", "para que elegiste",
                       "cuando el", "donde se", "diferencia entre", "definí", "definíí", "definime",
                       "definia", "explicá", "explicame", "contame", "describí", "compará", "nombrá",
                       "mencioná", "dame", "decime"):
            with self.subTest(signal=signal):
                prompt = f"{signal} un modelo de aprendizaje"
                result = live.interpret_question_candidate(f"sigamos con el parcial {prompt}", permissive=True)
                expected = f"¿{prompt}?" if signal != "diferencia entre" else f"¿Cuál es la {prompt}?"
                self.assertEqual(result.question, expected)
        for raw in ("qué es", "dame dos ejemplos", "buenísimo lo anotamos acá",
                    "eso se explica por ejemplo con datos", "si aguanta cuando quieras volver a probar"):
            with self.subTest(raw=raw):
                self.assertEqual(live.interpret_question_candidate(raw, permissive=True).question, "")

    def test_examen_oral_replaces_first_question_after_feedback(self):
        first = "en una frase qué es el F1 y para qué sirve"
        spoken = (
            "bien bien es la media armónica entre precisión y rico el sirve cuando quieres equilibrar ambos "
            "sobretodo si están es balanceados ahora chequeo rápido si la precisión es alta pero el rico les "
            "bajo el efe uno te queda más cerca de cuál de las dos"
        )
        self.assertEqual(len(spoken), 244)
        expected = [
            "¿en una frase, qué es el F1 y para qué sirve?",
            "¿si la precisión es alta pero el rico les bajo el efe uno te queda más cerca de cuál de las dos?",
        ]

        async def replay():
            transcripts, events = [], []
            session = live.InterviewLiveSession(
                "", transcripts.append, events.append, lambda _: None, mode="examen_oral",
            )
            session._api_key = "test-key"
            answers = [live.InterviewAssist(question, [], provider="test") for question in expected]
            with patch.object(live, "coach_assist", side_effect=answers) as coach:
                for prompt in (first, spoken):
                    midpoint = len(prompt) // 2
                    for delta in (prompt[:midpoint], prompt[midpoint:]):
                        await session._handle_message(SimpleNamespace(server_content=SimpleNamespace(
                            input_transcription=SimpleNamespace(text=delta),
                        )))
                    session._flush_utterance()
                    if session._coach_task:
                        await session._coach_task
                    session._flush_utterance()
            self.assertEqual("".join(transcripts).splitlines(), [first, spoken])
            self.assertEqual([call.args[1] for call in coach.call_args_list], expected)
            self.assertEqual([event.pregunta_es for event in events if event.partial], [
                f"Pregunta interpretada: {question}" for question in expected
            ])
            self.assertEqual([event.pregunta_es for event in events if not event.partial], expected)

        asyncio.run(replay())

    def test_replays_exam_instructions_from_the_same_session(self):
        cases = (
            ("dale si arrancamos de nuevo con el formato de parciales cortita si de a una primera de "
             "arranque definía gente inteligente en una frase y un ejemplo",
             "¿definí agente inteligente en una frase y un ejemplo?"),
            ("dale que son hiper para meto un ejemplo", "¿Qué son los hiperparámetros? Dame un ejemplo"),
            ("e unos cor no se dispara quieres otra este tema cambiamos de ver parámetros", ""),
            ("nada anne seguimos con el hola leía dale a rentamos tranqui en una frase tuya que es el club", ""),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(live.interpret_question_candidate(raw).question, expected)

    def test_extracts_only_the_terminal_ask_after_feedback(self):
        cases = (
            ("el intervalo anterior está bien ahora como se calcula la varianza", "como se calcula la varianza"),
            ("usaste la fórmula correcta chequeo rapido cual de los dos intervalos retenés", "cual de los dos intervalos retenés"),
            ("eso se entiende otra pregunta de cual de las dos métricas depende", "de cual de las dos métricas depende"),
            ("elegiste el intervalo correcto y si se repite la prueba que pasa con el error", "y si se repite la prueba que pasa con el error"),
            ("el último resultado era válido y si subimos el umbral baja el recall?", "y si subimos el umbral baja el recall"),
            ("la cuenta te dio bien; por que cambia el signo", "por que cambia el signo"),
            ("la cuenta te dio bien eso está correcto cómo lo comprobarías", "cómo lo comprobarías"),
            ("la cuenta está bien ahora qué es la precisión otra pregunta qué significa el recall", "qué significa el recall"),
            ("¿Qué cambia en el modelo y si se repite la prueba qué pasa con el error?", "Qué cambia en el modelo y si se repite la prueba qué pasa con el error"),
        )
        for raw, question in cases:
            with self.subTest(raw=raw):
                self.assertEqual(live.interpret_question_candidate(raw).question, f"¿{question}?")

    def test_recovers_exam_commands_after_preamble_and_preserves_format(self):
        for command in ("definí", "defina", "definime", "explicá", "explicame", "contame", "nombrá",
                        "mencioná", "describí", "compará", "dame un ejemplo de"):
            with self.subTest(command=command):
                prompt = f"{command} la entropía en una frase y un ejemplo"
                raw = f"ya quedó claro el tema anterior seguimos con el examen siguiente pregunta {prompt}"
                self.assertEqual(live.interpret_question_candidate(raw).question, f"¿{prompt}?")
        for term in ("hiper para meto", "hiper parámetro", "hiper parametros"):
            with self.subTest(term=term):
                result = live.interpret_question_candidate(f"dale que son {term} y dame un ejemplo")
                self.assertEqual(result.question, "¿Qué son los hiperparámetros? Dame un ejemplo")
                self.assertEqual(result.intent, "define")

    def test_does_not_promote_feedback_or_an_incomplete_follow_up(self):
        for raw in (
            "bien aclaramos la regla ahora como un ejemplo de foja te muestro este cálculo",
            "bien y si se repite la prueba el modelo se ajusta como siempre",
            "sabemos cuál de los métodos conviene usar en este caso",
            "se eligió el intervalo correcto que conserva el cambio de signo",
            "se hizo el chequeo rápido y salió todo bien",
            "el profesor definía gente de distintos ámbitos",
            "ahora chequeo rápido si sube la precisión de cuál de las",
            "esa es la definición que usamos ahora definí el",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(live.interpret_question_candidate(raw).question, "")

    def test_live_session_flush_forwards_recovered_questions_to_coach(self):
        captured: list[tuple[str, str]] = []

        def fake_coach(material, utterance, *args, **kwargs):
            captured.append((utterance, args[5]))
            return live.InterviewAssist("", [], provider="test")

        async def run_turns():
            session = live.InterviewLiveSession(
                ML_MATERIAL,
                lambda _: None,
                lambda _: None,
                lambda _: None,
                mode="resolver",
                answer_lang="es",
            )
            session._api_key = "test-key"
            session._loop = asyncio.get_running_loop()
            for spoken in (
                "qué es el ese uno escort",
                "en clasificación binaria que es el efe uno escolar y cómo se relaciona con precisión y recae en una sola frase",
                "hoy vimos la matriz de confusión durante la clase de clasificación",
            ):
                session._utterance_buf = spoken
                session._utterance_start_ts = 0.0
                session._last_transcript_ts = 0.1
                session._flush_utterance()
                if session._coach_task:
                    await session._coach_task

        with patch.object(live, "coach_assist", side_effect=fake_coach):
            asyncio.run(run_turns())

        self.assertEqual(
            [q for q, _ in captured],
            [
                "¿qué es el F1 score?",
                "¿en clasificación binaria que es el F1 score y cómo se relaciona con precisión y recall en una sola frase?",
            ],
        )


if __name__ == "__main__":
    unittest.main()
