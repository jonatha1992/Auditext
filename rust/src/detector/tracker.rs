//! Seguimiento de buffers STT, umbrales de silencio y disparo de turnos.

use std::time::{Duration, Instant};

use super::classifier::turn_key;
use super::rules::{
    QuestionInterpretation, infer_question_intent, interpret_question_candidate,
    looks_actionable_question, looks_complete_question,
};
use super::spoken_metrics::has_exam_context;

pub const FLUSH_FAST_DURATION: Duration = Duration::from_millis(650);
pub const FLUSH_ACTIONABLE_DURATION: Duration = Duration::from_millis(1200);
pub const FLUSH_IDLE_DURATION: Duration = Duration::from_millis(2500);
pub const ORPHAN_TTL: Duration = Duration::from_secs(7);
pub const ORPHAN_MAX_PARTS: usize = 2;
pub const ORPHAN_MAX_CHARS: usize = 240;
/// Una consigna que llega pegada a la pregunta anterior se contesta junto con ella.
pub const FOLLOW_UP_MERGE_WINDOW: Duration = Duration::from_secs(6);

#[derive(Debug, Clone, PartialEq)]
pub struct DetectedTurn {
    pub turn_id: u64,
    pub question: String,
    pub normalized: String,
    pub heard: String,
    pub intent: String,
    pub confidence: f64,
    pub reasons: Vec<String>,
    pub cancel_orphans: Vec<String>,
    pub antecedent: Option<String>,
    pub speech_end: Option<Instant>,
}

#[derive(Debug, Clone, PartialEq)]
pub enum TurnAction {
    None,
    Accepted(DetectedTurn),
    ClassifyCandidate {
        raw_turn: String,
        speech_end: Option<Instant>,
    },
}

pub fn idle_threshold(buffer: &str) -> Duration {
    if looks_complete_question(buffer) {
        FLUSH_FAST_DURATION
    } else if looks_actionable_question(buffer) {
        FLUSH_ACTIONABLE_DURATION
    } else {
        FLUSH_IDLE_DURATION
    }
}

pub struct TurnTracker {
    material: String,
    utterance_buf: String,
    live_partial: String,
    last_speech_ts: Option<Instant>,
    last_flushed_key: Option<String>,
    orphan_fragments: Vec<(String, Instant)>,
    last_accepted: Option<(String, Instant)>,
    next_turn_id: u64,
}

impl TurnTracker {
    pub fn new(material: impl Into<String>) -> Self {
        Self {
            material: material.into(),
            utterance_buf: String::new(),
            live_partial: String::new(),
            last_speech_ts: None,
            last_flushed_key: None,
            orphan_fragments: Vec::new(),
            last_accepted: None,
            next_turn_id: 1,
        }
    }

    pub fn set_material(&mut self, title: &str) {
        self.material = title.to_owned();
        self.reset_active_speech();
        self.orphan_fragments.clear();
        self.last_flushed_key = None;
        self.last_accepted = None;
    }

    pub fn material(&self) -> &str {
        &self.material
    }

    pub fn current_buffer(&self) -> String {
        match (self.utterance_buf.is_empty(), self.live_partial.is_empty()) {
            (true, true) => String::new(),
            (false, true) => self.utterance_buf.clone(),
            (true, false) => self.live_partial.clone(),
            (false, false) => format!("{} {}", self.utterance_buf, self.live_partial),
        }
    }

    pub fn on_partial(&mut self, text: &str, now: Instant) -> Option<String> {
        let trimmed = text.trim();
        if trimmed.is_empty() || trimmed == self.live_partial {
            return None;
        }
        self.live_partial.clear();
        self.live_partial.push_str(trimmed);
        self.last_speech_ts = Some(now);
        self.last_flushed_key = None;
        Some(self.current_buffer())
    }

    pub fn on_endpoint(&mut self, text: &str, now: Instant) -> TurnAction {
        self.live_partial.clear();
        let trimmed = text.trim();
        if trimmed.is_empty() {
            if self.utterance_buf.is_empty() {
                return TurnAction::None;
            }
            return self.flush_accumulated(now);
        }

        let key = turn_key(trimmed);
        if self.utterance_buf.is_empty()
            && !key.is_empty()
            && self.last_flushed_key.as_deref() == Some(key.as_str())
        {
            self.last_flushed_key = None;
            return TurnAction::None;
        }

        if !self.utterance_buf.is_empty() {
            self.utterance_buf.push(' ');
        }
        self.utterance_buf.push_str(trimmed);
        self.last_speech_ts = Some(now);
        self.flush_accumulated(now)
    }

    pub fn on_tick(&mut self, now: Instant) -> TurnAction {
        let buf = self.current_buffer();
        if buf.is_empty() {
            return TurnAction::None;
        }
        let Some(last) = self.last_speech_ts else {
            return TurnAction::None;
        };
        if now.saturating_duration_since(last) < idle_threshold(&buf) {
            return TurnAction::None;
        }
        self.utterance_buf.clear();
        self.live_partial.clear();
        self.last_flushed_key = Some(turn_key(&buf));
        self.process_closed_turn(&buf, now, Some(last))
    }

    pub fn accept_classified(
        &mut self,
        raw_turn: &str,
        question: String,
        speech_end: Option<Instant>,
    ) -> DetectedTurn {
        let raw_trimmed = raw_turn.trim();
        self.orphan_fragments
            .retain(|(frag, _)| frag != raw_trimmed);
        let question = self.merge_follow_up(question, Instant::now());
        let turn_id = self.allocate_turn_id();
        let intent = infer_question_intent(&question).to_string();
        DetectedTurn {
            turn_id,
            normalized: question.clone(),
            question,
            heard: raw_trimmed.to_string(),
            intent,
            confidence: 0.9,
            reasons: vec!["llm".to_string()],
            cancel_orphans: Vec::new(),
            antecedent: None,
            speech_end,
        }
    }

    pub fn reset_active_speech(&mut self) {
        self.utterance_buf.clear();
        self.live_partial.clear();
        self.last_speech_ts = None;
    }

    fn flush_accumulated(&mut self, now: Instant) -> TurnAction {
        let buf = std::mem::take(&mut self.utterance_buf);
        let speech_end = self.last_speech_ts.take();
        let trimmed = buf.trim();
        if trimmed.is_empty() {
            return TurnAction::None;
        }
        self.last_flushed_key = Some(turn_key(trimmed));
        self.process_closed_turn(trimmed, now, speech_end)
    }

    fn process_closed_turn(
        &mut self,
        fragment: &str,
        now: Instant,
        speech_end: Option<Instant>,
    ) -> TurnAction {
        let (interpretation, cancel_orphans, antecedent) = self.interpret_or_hold(fragment, now);
        if let Some(interp) = interpretation {
            let question = self.merge_follow_up(interp.question, now);
            let turn_id = self.allocate_turn_id();
            return TurnAction::Accepted(DetectedTurn {
                turn_id,
                question,
                normalized: interp.normalized,
                heard: fragment.to_string(),
                intent: interp.intent,
                confidence: interp.confidence,
                reasons: interp.reasons,
                cancel_orphans,
                antecedent,
                speech_end,
            });
        }
        TurnAction::ClassifyCandidate {
            raw_turn: fragment.to_string(),
            speech_end,
        }
    }

    /// Paridad con `interview_live._interpret_or_hold`.
    pub fn interpret_or_hold(
        &mut self,
        fragment: &str,
        now: Instant,
    ) -> (Option<QuestionInterpretation>, Vec<String>, Option<String>) {
        let fragment = fragment.trim();
        self.orphan_fragments
            .retain(|(_, ts)| now.saturating_duration_since(*ts) <= ORPHAN_TTL);

        let combined = if self.orphan_fragments.is_empty() {
            fragment.to_string()
        } else {
            let mut parts: Vec<&str> = self
                .orphan_fragments
                .iter()
                .map(|(text, _)| text.as_str())
                .collect();
            parts.push(fragment);
            parts.join(" ").trim().to_string()
        };

        let mut interpretation =
            interpret_question_candidate(&combined, &self.material, combined == fragment);
        let mut standalone: Option<QuestionInterpretation> = None;
        let mut cancel_orphans = Vec::new();

        if combined != fragment {
            let st = interpret_question_candidate(fragment, &self.material, true);
            if !interpretation.is_accepted() {
                interpretation = st.clone();
            } else if interpretation.question != st.question {
                cancel_orphans = self
                    .orphan_fragments
                    .iter()
                    .map(|(text, _)| text.clone())
                    .collect();
            }
            standalone = Some(st);
        }

        if interpretation.is_accepted() {
            let mut antecedent = None;
            if let Some(st) = standalone
                && interpretation.question == st.question
            {
                let joined: String = self
                    .orphan_fragments
                    .iter()
                    .map(|(t, _)| t.as_str())
                    .filter(|t| has_exam_context(t))
                    .collect::<Vec<_>>()
                    .join(" ");
                let trimmed: String = joined.trim().chars().take(160).collect();
                if !trimmed.is_empty() {
                    antecedent = Some(trimmed);
                }
            }
            self.orphan_fragments.clear();
            return (Some(interpretation), cancel_orphans, antecedent);
        }

        if !fragment.is_empty() {
            self.orphan_fragments.push((fragment.to_string(), now));
            if self.orphan_fragments.len() > ORPHAN_MAX_PARTS {
                let drop_count = self.orphan_fragments.len() - ORPHAN_MAX_PARTS;
                self.orphan_fragments.drain(0..drop_count);
            }
            while self
                .orphan_fragments
                .iter()
                .map(|(t, _)| t.chars().count())
                .sum::<usize>()
                > ORPHAN_MAX_CHARS
                && !self.orphan_fragments.is_empty()
            {
                self.orphan_fragments.remove(0);
            }
        }

        (None, Vec::new(), None)
    }

    fn merge_follow_up(&mut self, question: String, now: Instant) -> String {
        let merged = match &self.last_accepted {
            Some((previous, at))
                if now.saturating_duration_since(*at) <= FOLLOW_UP_MERGE_WINDOW
                    && !previous.contains(question.trim_end_matches('?')) =>
            {
                format!("{previous} {question}")
            }
            _ => question,
        };
        self.last_accepted = Some((merged.clone(), now));
        merged
    }

    fn allocate_turn_id(&mut self) -> u64 {
        let id = self.next_turn_id;
        self.next_turn_id += 1;
        id
    }
}
