//! Pruebas unitarias del detector de preguntas y TurnTracker.

use std::collections::HashMap;
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Duration, Instant};

use serde::Deserialize;

use super::classifier::{
    CLASSIFIER_TIMEOUT, ClassifierBackend, ClassifyFuture, QuestionClassifier,
};
use super::rules::{
    interpret_question_candidate, looks_actionable_question, looks_complete_question,
};
use super::tracker::{
    FLUSH_ACTIONABLE_DURATION, FLUSH_FAST_DURATION, FLUSH_IDLE_DURATION, TurnAction, TurnTracker,
    idle_threshold,
};

const PARITY_CORPUS_JSON: &str = include_str!("../../tests/fixtures/python_parity_corpus.json");

#[derive(Deserialize)]
struct ParityCase {
    group: String,
    id: String,
    input: String,
    expected_is_question: bool,
    stub_question: Option<String>,
    py_question: String,
    py_normalized: String,
    py_reasons: Vec<String>,
    py_intent: String,
    py_looks_complete: bool,
    py_looks_actionable: bool,
}

struct MapStubBackend {
    responses: HashMap<String, Option<String>>,
    calls: Arc<AtomicUsize>,
    delay: Duration,
}

impl MapStubBackend {
    fn new(responses: HashMap<String, Option<String>>, delay: Duration) -> (Self, Arc<AtomicUsize>) {
        let calls = Arc::new(AtomicUsize::new(0));
        (
            Self {
                responses,
                calls: Arc::clone(&calls),
                delay,
            },
            calls,
        )
    }
}

impl ClassifierBackend for MapStubBackend {
    fn classify_json<'a>(&'a self, payload: &'a str, _timeout: Duration) -> ClassifyFuture<'a> {
        Box::pin(async move {
            self.calls.fetch_add(1, Ordering::SeqCst);
            if !self.delay.is_zero() {
                tokio::time::sleep(self.delay).await;
            }
            let parsed: serde_json::Value =
                serde_json::from_str(payload).map_err(|e| e.to_string())?;
            let turno = parsed
                .get("turno")
                .and_then(|v| v.as_str())
                .unwrap_or("");
            match self.responses.get(turno) {
                Some(Some(q)) => Ok(serde_json::json!({
                    "es_pregunta": true,
                    "pregunta": q
                })
                .to_string()),
                _ => Ok(serde_json::json!({
                    "es_pregunta": false,
                    "pregunta": ""
                })
                .to_string()),
            }
        })
    }
}

struct FailingBackend;

impl ClassifierBackend for FailingBackend {
    fn classify_json<'a>(&'a self, _payload: &'a str, _timeout: Duration) -> ClassifyFuture<'a> {
        Box::pin(async { Err("simulated failure".to_string()) })
    }
}

#[test]
fn parity_corpus_rules_match_python_exactly() {
    let cases: Vec<ParityCase> =
        serde_json::from_str(PARITY_CORPUS_JSON).expect("valid python_parity_corpus.json");
    assert_eq!(cases.len(), 82);

    let mut real_q_tp = 0usize;
    let mut real_q_total = 0usize;
    let mut real_fp = 0usize;
    let mut real_n_total = 0usize;
    let mut feedback_fp = 0usize;
    let mut nominal_tp = 0usize;
    let mut nominal_q_total = 0usize;
    let mut nominal_fp = 0usize;
    let mut nominal_n_total = 0usize;
    let mut diffs = Vec::new();

    for case in &cases {
        let res = interpret_question_candidate(&case.input, "", true);
        let complete = looks_complete_question(&case.input);
        let actionable = looks_actionable_question(&case.input);

        if res.question != case.py_question
            || res.normalized != case.py_normalized
            || res.reasons != case.py_reasons
            || res.intent != case.py_intent
            || complete != case.py_looks_complete
            || actionable != case.py_looks_actionable
        {
            diffs.push(format!(
                "{} ({}): got q={:?} norm={:?} reasons={:?} intent={:?} complete={} actionable={} | py q={:?} norm={:?} reasons={:?} intent={:?} complete={} actionable={}",
                case.id,
                case.group,
                res.question,
                res.normalized,
                res.reasons,
                res.intent,
                complete,
                actionable,
                case.py_question,
                case.py_normalized,
                case.py_reasons,
                case.py_intent,
                case.py_looks_complete,
                case.py_looks_actionable,
            ));
        }

        if case.group == "real_48" {
            if case.expected_is_question {
                real_q_total += 1;
                if res.is_accepted() {
                    real_q_tp += 1;
                }
            } else {
                real_n_total += 1;
                if res.is_accepted() {
                    real_fp += 1;
                }
            }
        } else if case.group == "feedback_5" && res.is_accepted() {
            feedback_fp += 1;
        } else if case.group == "nominal_11" {
            if case.expected_is_question {
                nominal_q_total += 1;
                if res.is_accepted() {
                    nominal_tp += 1;
                }
            } else {
                nominal_n_total += 1;
                if res.is_accepted() {
                    nominal_fp += 1;
                }
            }
        }
    }

    assert!(
        diffs.is_empty(),
        "Diferencias Rust vs Python ({}):\n{}",
        diffs.len(),
        diffs.join("\n")
    );
    assert_eq!((real_q_tp, real_q_total), (12, 12));
    assert_eq!((real_fp, real_n_total), (0, 36));
    assert_eq!(feedback_fp, 0);
    assert_eq!((nominal_tp, nominal_q_total), (7, 7));
    assert_eq!((nominal_fp, nominal_n_total), (0, 4));
}

#[tokio::test]
async fn parity_corpus_hybrid_with_stub_reaches_31_of_31_and_0_of_51_fp() {
    let cases: Vec<ParityCase> =
        serde_json::from_str(PARITY_CORPUS_JSON).expect("valid python_parity_corpus.json");
    let stub_map: HashMap<String, Option<String>> = cases
        .iter()
        .map(|c| (c.input.clone(), c.stub_question.clone()))
        .collect();
    let (backend, _calls) = MapStubBackend::new(stub_map, Duration::ZERO);
    let classifier = QuestionClassifier::new(Some(Arc::new(backend)), CLASSIFIER_TIMEOUT);

    let mut tp = 0usize;
    let mut total_q = 0usize;
    let mut fp = 0usize;
    let mut total_n = 0usize;

    for case in &cases {
        let rules_res = interpret_question_candidate(&case.input, "", true);
        let accepted = if rules_res.is_accepted() {
            true
        } else {
            classifier.classify_now(&case.input, "").await.is_some()
        };

        if case.expected_is_question {
            total_q += 1;
            if accepted {
                tp += 1;
            }
        } else {
            total_n += 1;
            if accepted {
                fp += 1;
            }
        }
    }

    assert_eq!((tp, total_q), (31, 31));
    assert_eq!((fp, total_n), (0, 51));
}

#[tokio::test]
async fn classifier_respects_min_words_lru_128_and_fail_closed() {
    let mut map = HashMap::new();
    map.insert(
        "el f1 y la precisión son exactamente lo mismo".to_string(),
        Some("¿El F1 y la precisión son lo mismo?".to_string()),
    );
    let (backend, calls) = MapStubBackend::new(map, Duration::ZERO);
    let classifier = QuestionClassifier::with_capacity(Some(Arc::new(backend)), CLASSIFIER_TIMEOUT, 2);

    // <4 palabras útiles no consulta backend
    assert!(classifier.classify_now("claro sí bueno dale", "").await.is_none());
    assert_eq!(calls.load(Ordering::SeqCst), 0);

    // Primera llamada consulta backend, segunda sale de caché
    let first = classifier
        .classify_now("el f1 y la precisión son exactamente lo mismo", "")
        .await;
    assert_eq!(first.as_deref(), Some("¿El F1 y la precisión son lo mismo?"));
    let second = classifier
        .classify_now("el f1 y la precisión son exactamente lo mismo", "")
        .await;
    assert_eq!(second, first);
    assert_eq!(calls.load(Ordering::SeqCst), 1);

    // Evicción LRU al superar capacidad
    let _ = classifier
        .classify_now("otro turno ambiguo con varias palabras útiles", "")
        .await;
    let _ = classifier
        .classify_now("tercer turno ambiguo diferente con palabras útiles", "")
        .await;
    assert_eq!(classifier.cache_len(), 2);

    // Timeout no emite
    let (slow_backend, _) = MapStubBackend::new(HashMap::new(), Duration::from_millis(200));
    let slow = QuestionClassifier::new(Some(Arc::new(slow_backend)), Duration::from_millis(30));
    assert!(
        slow.classify_now("turno ambiguo suficientemente largo para clasificar", "")
            .await
            .is_none()
    );

    // Error de backend no emite
    let failing = QuestionClassifier::new(Some(Arc::new(FailingBackend)), CLASSIFIER_TIMEOUT);
    assert!(
        failing
            .classify_now("turno ambiguo suficientemente largo para clasificar", "")
            .await
            .is_none()
    );
}

#[test]
fn turn_tracker_handles_silence_thresholds_orphans_and_single_emission() {
    assert_eq!(
        idle_threshold("¿Qué es la función de utilidad?"),
        FLUSH_FAST_DURATION
    );
    assert_eq!(
        idle_threshold("qué diferencia hay entre precisión y recall en clasificación binaria"),
        FLUSH_ACTIONABLE_DURATION
    );
    assert_eq!(
        idle_threshold("estábamos viendo un tema de redes"),
        FLUSH_IDLE_DURATION
    );

    let mut tracker = TurnTracker::new("");
    let t0 = Instant::now();

    // Parcial -> silencio rápido -> emite una sola vez aunque luego llegue endpoint igual
    tracker.on_partial("¿Qué es la función de utilidad?", t0);
    assert!(matches!(tracker.on_tick(t0 + Duration::from_millis(400)), TurnAction::None));
    let action = tracker.on_tick(t0 + Duration::from_millis(700));
    let TurnAction::Accepted(turn) = action else {
        panic!("se esperaba TurnAction::Accepted tras 0.65 s");
    };
    assert_eq!(turn.turn_id, 1);
    assert_eq!(turn.question, "¿Qué es la función de utilidad?");

    // Endpoint duplicado tras flush por silencio no vuelve a emitir
    assert_eq!(
        tracker.on_endpoint("¿Qué es la función de utilidad?", t0 + Duration::from_millis(800)),
        TurnAction::None
    );

    // Fragmento huérfano + segunda parte se unen dentro del TTL de 7 s
    let t1 = t0 + Duration::from_secs(2);
    let hold = tracker.on_endpoint("en clasificación binaria", t1);
    assert!(matches!(hold, TurnAction::ClassifyCandidate { .. }));
    let joined = tracker.on_endpoint("qué diferencia hay entre precisión y recall", t1 + Duration::from_secs(2));
    let TurnAction::Accepted(turn2) = joined else {
        panic!("se esperaba unión de fragmento huérfano");
    };
    assert_eq!(turn2.turn_id, 2);
    assert!(turn2.question.to_lowercase().contains("precisión y recall"));

    // Devolución seguida de pregunta separa solo la consigna final
    let t2 = t1 + Duration::from_secs(10);
    let fb = tracker.on_endpoint(
        "Muy buena respuesta sobre regresión, ahora explicame qué es el sobreajuste",
        t2,
    );
    let TurnAction::Accepted(turn3) = fb else {
        panic!("se esperaba separación de pregunta tras devolución");
    };
    assert_eq!(turn3.turn_id, 3);
    assert!(!turn3.question.to_lowercase().contains("muy buena respuesta"));
    assert!(turn3.question.to_lowercase().contains("sobreajuste"));
}

#[test]
fn question_followed_by_command_keeps_both() {
    let marked = "¿Qué pasa si suben las métricas de entrenamiento y validación o baja la pérdida en ambas? Explicá el descenso del gradiente.";
    let plain = "Qué pasa si suben las métricas de entrenamiento y validación o baja la pérdida en ambas. Explicá el descenso del gradiente";
    for text in [marked, plain] {
        let question = super::rules::interpret_question_candidate(text, "IA", true).question;
        assert!(question.contains("pérdida en ambas"), "{question}");
        assert!(question.contains("descenso del gradiente"), "{question}");
    }
}

#[test]
fn two_endpoints_in_a_row_produce_two_turns() {
    let mut tracker = super::tracker::TurnTracker::new("IA");
    let now = std::time::Instant::now();
    let first = tracker.on_endpoint("¿Qué pasa si suben las métricas de entrenamiento y validación o baja la pérdida en ambas?", now);
    let second = tracker.on_endpoint("Explicá el descenso del gradiente.", now + std::time::Duration::from_secs(1));
    let super::tracker::TurnAction::Accepted(_) = first else { panic!("{first:?}") };
    let super::tracker::TurnAction::Accepted(merged) = second else { panic!("{second:?}") };
    assert!(merged.question.contains("pérdida en ambas"), "{}", merged.question);
    assert!(merged.question.contains("descenso del gradiente"), "{}", merged.question);

    let later = tracker.on_endpoint("¿Qué es una red neuronal convolucional?", now + std::time::Duration::from_secs(20));
    let super::tracker::TurnAction::Accepted(alone) = later else { panic!("{later:?}") };
    assert!(!alone.question.contains("gradiente"), "{}", alone.question);
}
