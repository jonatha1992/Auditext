//! Pruebas de sesión, fallback y cancelación del coach.

use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use super::chain::{ChainConfig, CoachEvent, ProviderChain};
use super::prompt::{AnswerLang, AssistMode, QuestionIntent};
use super::provider::{ErrorKind, Provider, ProviderError, ProviderFuture, StreamRequest};
use super::session::{CoachSession, CoachTurnRequest};

struct StubProvider {
    name: String,
    chunks: Vec<String>,
    chunk_delay: Duration,
    fail_with: Option<ErrorKind>,
    calls: Arc<AtomicUsize>,
}

impl StubProvider {
    fn ok(name: &str, chunks: &[&str], chunk_delay: Duration) -> Self {
        Self {
            name: name.to_string(),
            chunks: chunks.iter().map(|s| (*s).to_string()).collect(),
            chunk_delay,
            fail_with: None,
            calls: Arc::new(AtomicUsize::new(0)),
        }
    }

    fn failing(name: &str, kind: ErrorKind) -> Self {
        Self {
            name: name.to_string(),
            chunks: Vec::new(),
            chunk_delay: Duration::ZERO,
            fail_with: Some(kind),
            calls: Arc::new(AtomicUsize::new(0)),
        }
    }
}

impl Provider for StubProvider {
    fn name(&self) -> &str {
        &self.name
    }

    fn model(&self) -> &str {
        "stub-model"
    }

    fn is_configured(&self) -> bool {
        true
    }

    fn stream_generate<'a>(
        &'a self,
        req: StreamRequest,
        mut on_chunk: Box<dyn FnMut(&str) + Send + 'a>,
    ) -> ProviderFuture<'a> {
        Box::pin(async move {
            self.calls.fetch_add(1, Ordering::SeqCst);
            if let Some(kind) = self.fail_with {
                return Err(ProviderError::new(&self.name, kind, "simulated failure"));
            }
            let mut full = String::new();
            for piece in &self.chunks {
                if !self.chunk_delay.is_zero() {
                    tokio::select! {
                        biased;
                        _ = req.cancel.cancelled() => return Err(ProviderError::cancelled(&self.name)),
                        _ = tokio::time::sleep(self.chunk_delay) => {}
                    }
                }
                if req.cancel.is_cancelled() {
                    return Err(ProviderError::cancelled(&self.name));
                }
                full.push_str(piece);
                on_chunk(piece);
            }
            Ok(full)
        })
    }
}

#[tokio::test]
async fn streaming_chunks_emit_incremental_deltas_with_turn_id() {
    let stub = Arc::new(StubProvider::ok(
        "DeepSeek",
        &[
            "R: La **función de utilidad** ",
            "mide qué tan bueno es un estado.\n",
            "A: Por ejemplo, un agente elige el estado de mayor puntaje.\n",
            "P: Qué es una función de utilidad\n",
            "I: puntaje por estado; agente racional",
        ],
        Duration::from_millis(5),
    ));
    let chain = Arc::new(ProviderChain::new(vec![stub], ChainConfig::default()));
    let session = CoachSession::new(chain, tokio::runtime::Handle::current());
    let events = Arc::new(Mutex::new(Vec::<CoachEvent>::new()));
    let events_cb = Arc::clone(&events);

    let handle = session
        .submit(
            CoachTurnRequest {
                turn_id: 7,
                question: "¿Qué es una función de utilidad?".to_string(),
                context: String::new(),
                mode: AssistMode::ExamenOral,
                answer_lang: AnswerLang::Es,
                intent: QuestionIntent::Define,
            },
            move |ev| events_cb.lock().unwrap().push(ev),
        )
        .expect("turn spawned");
    handle.await.unwrap();

    let collected = events.lock().unwrap().clone();
    let mut answer = String::new();
    let mut details = String::new();
    let mut ideas = Vec::new();
    let mut completed = false;
    for ev in &collected {
        match ev {
            CoachEvent::AnswerDelta { turn_id, chunk } => {
                assert_eq!(*turn_id, 7);
                answer.push_str(chunk);
            }
            CoachEvent::DetailsDelta { turn_id, chunk } => {
                assert_eq!(*turn_id, 7);
                details.push_str(chunk);
            }
            CoachEvent::IdeasUpdated { turn_id, ideas: i } => {
                assert_eq!(*turn_id, 7);
                ideas = i.clone();
            }
            CoachEvent::TurnCompleted {
                turn_id, provider, ..
            } => {
                assert_eq!(*turn_id, 7);
                assert_eq!(provider, "DeepSeek");
                completed = true;
            }
            other => panic!("unexpected event: {other:?}"),
        }
    }
    assert!(completed);
    assert_eq!(answer, "La **función de utilidad** mide qué tan bueno es un estado.");
    assert!(details.contains("• Por ejemplo, un agente elige el estado de mayor puntaje."));
    assert_eq!(ideas, vec!["puntaje por estado", "agente racional"]);
    assert_eq!(session.history_len(), 2);
}

#[tokio::test]
async fn fallback_moves_to_next_provider_and_disables_auth_failed_provider() {
    let p1 = Arc::new(StubProvider::failing("DeepSeek", ErrorKind::Auth));
    let p1_calls = Arc::clone(&p1.calls);
    let p2 = Arc::new(StubProvider::failing("Groq", ErrorKind::Network));
    let p3 = Arc::new(StubProvider::ok(
        "NVIDIA",
        &["R: Respuesta desde **NVIDIA**.\nP: Pregunta\nI: clave 1"],
        Duration::ZERO,
    ));

    let chain = Arc::new(ProviderChain::new(vec![p1, p2, p3], ChainConfig::default()));
    let session = CoachSession::new(chain, tokio::runtime::Handle::current());
    let events = Arc::new(Mutex::new(Vec::<CoachEvent>::new()));

    for turn_id in [1u64, 2u64] {
        let ev_cb = Arc::clone(&events);
        let h = session
            .submit(
                CoachTurnRequest {
                    turn_id,
                    question: "¿Qué es F1?".to_string(),
                    context: String::new(),
                    mode: AssistMode::Resolver,
                    answer_lang: AnswerLang::Es,
                    intent: QuestionIntent::Define,
                },
                move |ev| ev_cb.lock().unwrap().push(ev),
            )
            .unwrap();
        h.await.unwrap();
    }

    assert_eq!(p1_calls.load(Ordering::SeqCst), 1);
    let completed_providers: Vec<String> = events
        .lock()
        .unwrap()
        .iter()
        .filter_map(|e| match e {
            CoachEvent::TurnCompleted { provider, .. } => Some(provider.clone()),
            _ => None,
        })
        .collect();
    assert_eq!(completed_providers, vec!["NVIDIA", "NVIDIA"]);
}

#[tokio::test]
async fn newer_turn_cancels_in_flight_and_discards_stale_turn_id() {
    let slow = Arc::new(StubProvider::ok(
        "DeepSeek",
        &[
            "R: Respuesta lenta ",
            "que nunca debería completarse.\nP: Vieja\nI: vieja",
        ],
        Duration::from_millis(80),
    ));
    let chain = Arc::new(ProviderChain::new(vec![slow], ChainConfig::default()));
    let session = CoachSession::new(chain, tokio::runtime::Handle::current());
    let events = Arc::new(Mutex::new(Vec::<CoachEvent>::new()));

    let ev1 = Arc::clone(&events);
    let h1 = session
        .submit(
            CoachTurnRequest {
                turn_id: 10,
                question: "Pregunta vieja".to_string(),
                context: String::new(),
                mode: AssistMode::Resolver,
                answer_lang: AnswerLang::Es,
                intent: QuestionIntent::None,
            },
            move |ev| ev1.lock().unwrap().push(ev),
        )
        .unwrap();

    tokio::time::sleep(Duration::from_millis(15)).await;

    assert!(
        session
            .submit(
                CoachTurnRequest {
                    turn_id: 9,
                    question: "Muy vieja".to_string(),
                    context: String::new(),
                    mode: AssistMode::Resolver,
                    answer_lang: AnswerLang::Es,
                    intent: QuestionIntent::None,
                },
                |_| {},
            )
            .is_none()
    );

    let ev2 = Arc::clone(&events);
    let h2 = session
        .submit(
            CoachTurnRequest {
                turn_id: 11,
                question: "Pregunta nueva".to_string(),
                context: String::new(),
                mode: AssistMode::Resolver,
                answer_lang: AnswerLang::Es,
                intent: QuestionIntent::None,
            },
            move |ev| ev2.lock().unwrap().push(ev),
        )
        .unwrap();

    h1.await.unwrap();
    h2.await.unwrap();

    let list = events.lock().unwrap().clone();
    assert!(!list.iter().any(|e| matches!(
        e,
        CoachEvent::TurnCompleted { turn_id: 10, .. }
            | CoachEvent::AnswerDelta { turn_id: 10, .. }
    )));
    assert!(list.iter().any(|e| matches!(
        e,
        CoachEvent::TurnCompleted { turn_id: 11, .. }
    )));
}

#[tokio::test]
async fn stop_cancels_in_flight_and_blocks_future_submissions() {
    let slow = Arc::new(StubProvider::ok(
        "DeepSeek",
        &["R: Parte 1 ", "Parte 2\nP: P\nI: i"],
        Duration::from_millis(120),
    ));
    let chain = Arc::new(ProviderChain::new(vec![slow], ChainConfig::default()));
    let session = CoachSession::new(chain, tokio::runtime::Handle::current());
    let events = Arc::new(Mutex::new(Vec::<CoachEvent>::new()));
    let ev_cb = Arc::clone(&events);

    let h = session
        .submit(
            CoachTurnRequest {
                turn_id: 1,
                question: "Pregunta".to_string(),
                context: String::new(),
                mode: AssistMode::Resolver,
                answer_lang: AnswerLang::Es,
                intent: QuestionIntent::None,
            },
            move |ev| ev_cb.lock().unwrap().push(ev),
        )
        .unwrap();

    tokio::time::sleep(Duration::from_millis(15)).await;
    session.stop();
    h.await.unwrap();

    assert!(events.lock().unwrap().is_empty());
    assert!(
        session
            .submit(
                CoachTurnRequest {
                    turn_id: 2,
                    question: "Otra".to_string(),
                    context: String::new(),
                    mode: AssistMode::Resolver,
                    answer_lang: AnswerLang::Es,
                    intent: QuestionIntent::None,
                },
                |_| {},
            )
            .is_none()
    );
}
