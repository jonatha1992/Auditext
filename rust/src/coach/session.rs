//! Sesión de turnos del coach en Tokio con cancelación y estado.

use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use tokio::runtime::Handle;
use tokio::task::JoinHandle;

use super::chain::{CoachEvent, ProviderChain};
use super::history::{DEFAULT_PROMPT_HISTORY_TURNS, HistoryBuffer};
use super::prompt::{AnswerLang, AssistMode, PromptInput, QuestionIntent, build_coach_prompt};
use super::provider::{CancelToken, token_budget_for_mode};

#[derive(Debug, Clone)]
pub struct CoachTurnRequest {
    pub turn_id: u64,
    pub question: String,
    pub context: String,
    pub mode: AssistMode,
    pub answer_lang: AnswerLang,
    pub intent: QuestionIntent,
}

pub struct CoachSession {
    chain: Arc<ProviderChain>,
    history: Arc<Mutex<HistoryBuffer>>,
    active_turn_id: Arc<AtomicU64>,
    stopped: Arc<AtomicBool>,
    current_cancel: Mutex<Option<CancelToken>>,
    runtime: Handle,
}

impl CoachSession {
    pub fn new(chain: Arc<ProviderChain>, runtime: Handle) -> Self {
        Self {
            chain,
            history: Arc::new(Mutex::new(HistoryBuffer::default())),
            active_turn_id: Arc::new(AtomicU64::new(0)),
            stopped: Arc::new(AtomicBool::new(false)),
            current_cancel: Mutex::new(None),
            runtime,
        }
    }

    #[cfg(test)]
    pub fn history_len(&self) -> usize {
        self.history
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .len()
    }

    /// Cancel any in-flight generation immediately (called on Detener or new turn).
    pub fn cancel_current(&self) {
        if let Some(token) = self
            .current_cancel
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .take()
        {
            token.cancel();
        }
    }

    pub fn stop(&self) {
        self.stopped.store(true, Ordering::SeqCst);
        self.active_turn_id.fetch_add(1, Ordering::SeqCst);
        self.cancel_current();
    }

    /// Start streaming an answer for `req.turn_id`. Cancels any prior in-flight turn.
    /// Returns `None` if the session is stopped or `req.turn_id` is older than active.
    pub fn submit<F>(&self, req: CoachTurnRequest, mut on_event: F) -> Option<JoinHandle<()>>
    where
        F: FnMut(CoachEvent) + Send + 'static,
    {
        if self.stopped.load(Ordering::SeqCst) {
            return None;
        }
        let prev = self.active_turn_id.load(Ordering::SeqCst);
        if req.turn_id < prev {
            return None;
        }
        self.active_turn_id.store(req.turn_id, Ordering::SeqCst);
        self.cancel_current();

        let cancel = CancelToken::new();
        *self
            .current_cancel
            .lock()
            .unwrap_or_else(|e| e.into_inner()) = Some(cancel.clone());

        let history_for_prompt = {
            let mut hist = self.history.lock().unwrap_or_else(|e| e.into_inner());
            let snapshot = hist.format_recent(DEFAULT_PROMPT_HISTORY_TURNS);
            hist.push_interlocutor(&req.question);
            snapshot
        };

        let prompt = build_coach_prompt(&PromptInput {
            mode: req.mode,
            answer_lang: req.answer_lang,
            context: &req.context,
            utterance: &req.question,
            history: &history_for_prompt,
            intent: req.intent,
        });
        let max_tokens = token_budget_for_mode(req.mode);
        let chain = Arc::clone(&self.chain);
        let history = Arc::clone(&self.history);
        let active_turn_id = Arc::clone(&self.active_turn_id);
        let turn_id = req.turn_id;

        Some(self.runtime.spawn(async move {
            let outcome = chain
                .stream_turn(
                    turn_id,
                    prompt,
                    max_tokens,
                    cancel,
                    &active_turn_id,
                    |ev| {
                        if active_turn_id.load(Ordering::SeqCst) == turn_id {
                            on_event(ev);
                        }
                    },
                )
                .await;

            if let Ok(done) = outcome
                && active_turn_id.load(Ordering::SeqCst) == turn_id
                && !done.assist.answer_plain.is_empty()
            {
                history
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .push_assistant(&done.assist.answer_plain);
            }
        }))
    }
}
