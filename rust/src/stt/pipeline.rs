//! Pipeline de procesamiento STT -> detector de turnos -> coach.

use std::sync::Arc;
use std::time::Instant;

use crossbeam_channel::Sender;

use crate::coach::{
    AnswerLang, AssistMode, CoachEvent, CoachSession, CoachTurnRequest, MAX_CONTEXT_CHARS,
    QuestionIntent,
};
use crate::detector::{DetectedTurn, QuestionClassifier, TurnAction, TurnTracker};
use crate::domain::events::UiEvent;
use crate::interview::Preparation;
use crate::rag::{SqliteMaterial, resolve_prompt_context};

pub(super) struct PipelineContext<'a> {
    pub tracker: &'a TurnTracker,
    pub classifier: &'a QuestionClassifier,
    pub coach: &'a CoachSession,
    pub material: Option<&'a SqliteMaterial>,
    pub interview: Option<&'a Preparation>,
    pub rt_handle: &'a tokio::runtime::Handle,
    pub classified_tx: &'a Sender<(String, String, Option<Instant>)>,
    pub event_tx: &'a Sender<UiEvent>,
    pub wake: &'a Arc<dyn Fn() + Send + Sync>,
}

pub(super) fn emit(
    event_tx: &Sender<UiEvent>,
    wake: &Arc<dyn Fn() + Send + Sync>,
    event: UiEvent,
) {
    if event_tx.send(event).is_ok() {
        wake();
    }
}

pub(super) fn handle_turn_action(action: TurnAction, ctx: &PipelineContext<'_>) {
    match action {
        TurnAction::None => {}
        TurnAction::Accepted(detected) => {
            for orphan in &detected.cancel_orphans {
                ctx.classifier.cancel(orphan);
            }
            dispatch_detected_turn(detected, ctx);
        }
        TurnAction::ClassifyCandidate {
            raw_turn,
            speech_end,
        } => {
            let tx = ctx.classified_tx.clone();
            let raw_clone = raw_turn.clone();
            ctx.classifier
                .schedule(ctx.rt_handle, &raw_turn, ctx.tracker.material(), move |question| {
                    let _ = tx.send((raw_clone.clone(), question, speech_end));
                });
        }
    }
}

pub(super) fn dispatch_detected_turn(detected: DetectedTurn, ctx: &PipelineContext<'_>) {
    let turn_id = detected.turn_id;
    let speech_end = detected.speech_end.unwrap_or_else(Instant::now);
    let detect_ms = speech_end.elapsed().as_secs_f64() * 1000.0;
    eprintln!(
        "[pipeline] turn_id={turn_id} detected detect_ms={detect_ms:.1} q_chars={} heard_chars={}",
        detected.question.chars().count(),
        detected.heard.chars().count()
    );

    emit(
        ctx.event_tx,
        ctx.wake,
        UiEvent::TurnStarted {
            turn_id,
            question: detected.question.clone(),
            heard: detected.heard,
        },
    );

    let context = if let Some(preparation) = ctx.interview {
        preparation.context(ctx.material, &detected.question)
    } else if let Some(material) = ctx.material {
        let rag_start = Instant::now();
        let resolved = resolve_prompt_context(material, &detected.question, MAX_CONTEXT_CHARS);
        let rag_ms = rag_start.elapsed().as_secs_f64() * 1000.0;
        match resolved {
            Some(text) => {
                eprintln!(
                    "[pipeline] turn_id={turn_id} rag_ms={rag_ms:.2} ctx_chars={}",
                    text.chars().count()
                );
                text
            }
            None => {
                eprintln!("[pipeline] turn_id={turn_id} rag_ms={rag_ms:.2} ctx_chars=0 local_validation");
                emit(
                    ctx.event_tx,
                    ctx.wake,
                    UiEvent::AnswerDelta {
                        turn_id,
                        chunk: "No se entendió con claridad el término de la pregunta; pedí que la repitan."
                            .to_string(),
                    },
                );
                emit(
                    ctx.event_tx,
                    ctx.wake,
                    UiEvent::IdeasUpdated {
                        turn_id,
                        ideas: vec![
                            "transcripción dudosa".to_string(),
                            "no inventar definiciones".to_string(),
                        ],
                    },
                );
                emit(ctx.event_tx, ctx.wake, UiEvent::TurnCompleted { turn_id });
                return;
            }
        }
    } else {
        String::new()
    };

    let req = CoachTurnRequest {
        turn_id,
        question: detected.question,
        context,
        mode: AssistMode::from_str_lossy(if ctx.interview.is_some() { "entrevista" } else { "resolver" }),
        answer_lang: AnswerLang::from_str_lossy("es"),
        intent: QuestionIntent::from_str_lossy(&detected.intent),
    };

    let ui_tx = ctx.event_tx.clone();
    let ui_wake = Arc::clone(ctx.wake);
    let mut first_delta_logged = false;

    ctx.coach.submit(req, move |ev| match ev {
        CoachEvent::AnswerDelta { turn_id, chunk } => {
            if !first_delta_logged {
                first_delta_logged = true;
                let from_end_ms = speech_end.elapsed().as_secs_f64() * 1000.0;
                eprintln!("[pipeline] turn_id={turn_id} first_text_ms={from_end_ms:.1}");
            }
            emit(&ui_tx, &ui_wake, UiEvent::AnswerDelta { turn_id, chunk });
        }
        CoachEvent::DetailsDelta { turn_id, chunk } => {
            emit(&ui_tx, &ui_wake, UiEvent::DetailsDelta { turn_id, chunk });
        }
        CoachEvent::IdeasUpdated { turn_id, ideas } => {
            emit(&ui_tx, &ui_wake, UiEvent::IdeasUpdated { turn_id, ideas });
        }
        CoachEvent::TurnCompleted {
            turn_id,
            provider,
            ttft_ms,
            total_ms,
        } => {
            let end_to_end_ms = speech_end.elapsed().as_secs_f64() * 1000.0;
            eprintln!(
                "[pipeline] turn_id={turn_id} completed provider={provider} ttft_ms={ttft_ms:?} total_ms={total_ms} end_to_end_ms={end_to_end_ms:.1}"
            );
            emit(&ui_tx, &ui_wake, UiEvent::TurnCompleted { turn_id });
        }
        CoachEvent::TurnFailed { turn_id, reason } => {
            eprintln!("[pipeline] turn_id={turn_id} failed");
            emit(&ui_tx, &ui_wake, UiEvent::TurnFailed { turn_id, reason });
        }
        CoachEvent::TurnCancelled { turn_id } => {
            eprintln!("[pipeline] turn_id={turn_id} cancelled");
        }
    });
}
