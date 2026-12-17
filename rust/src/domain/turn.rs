//! Modelo de turno, estado de sesión y estado principal `ResolverState`.

use std::collections::VecDeque;

use crate::rag::SubjectRef;

use super::events::{TtsState, UiEvent};

pub const HISTORY_LIMIT: usize = 20;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SessionStatus {
    Starting,
    Listening,
    Streaming,
    Paused,
    Stopped,
    Unavailable,
}

impl SessionStatus {
    pub fn label(self) -> &'static str {
        match self {
            Self::Starting => "Iniciando audio…",
            Self::Listening => "Escuchando",
            Self::Streaming => "Respondiendo…",
            Self::Paused => "En pausa",
            Self::Stopped => "Sesión detenida",
            Self::Unavailable => "Sin motor de voz",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Turn {
    pub turn_id: u64,
    pub question: String,
    pub answer: String,
    pub ideas: Vec<String>,
    pub details: String,
    pub heard: String,
}

impl Turn {
    pub fn empty(turn_id: u64) -> Self {
        Self {
            turn_id,
            question: String::new(),
            answer: String::new(),
            ideas: Vec::new(),
            details: String::new(),
            heard: String::new(),
        }
    }
}

#[derive(Debug, Clone)]
pub struct ResolverState {
    pub active_turn: Turn,
    pub status: SessionStatus,
    pub status_detail: Option<String>,
    pub streaming: bool,
    pub subjects: Vec<SubjectRef>,
    pub selected_subject: Option<SubjectRef>,
    pub speaking: bool,
    pub live_heard: String,
    history: VecDeque<Turn>,
    history_index: Option<usize>,
}

impl ResolverState {
    pub fn new(initial_turn: Turn, status: SessionStatus) -> Self {
        Self {
            live_heard: initial_turn.heard.clone(),
            active_turn: initial_turn,
            status,
            status_detail: None,
            streaming: false,
            subjects: Vec::new(),
            selected_subject: None,
            speaking: false,
            history: VecDeque::new(),
            history_index: None,
        }
    }

    pub fn preload_history(&mut self, turns: Vec<Turn>) {
        self.history = turns.into();
        self.history_index = self.history.len().checked_sub(1);
    }

    pub fn displayed_turn(&self) -> &Turn {
        self.history_index
            .map_or(&self.active_turn, |index| &self.history[index])
    }

    pub fn history_position(&self) -> (usize, usize) {
        let total = self.history.len() + usize::from(!self.active_turn.question.is_empty());
        (self.history_index.map_or(total, |index| index + 1), total)
    }

    pub fn show_history_position(&mut self, position: usize) {
        self.history_index = position
            .checked_sub(1)
            .filter(|&index| index < self.history.len());
    }

    pub fn displayed_heard(&self) -> &str {
        if self.history_index.is_some() {
            &self.displayed_turn().heard
        } else {
            &self.live_heard
        }
    }

    fn finish_turn(&mut self) {
        self.streaming = false;
        if self.status == SessionStatus::Streaming {
            self.status = SessionStatus::Listening;
        }
    }

    fn set_status(&mut self, status: SessionStatus) {
        self.status = status;
        if matches!(status, SessionStatus::Stopped | SessionStatus::Unavailable) {
            self.streaming = false;
        }
    }

    /// Aplica un evento proveniente de workers. Descarta cualquier evento
    /// perteneciente a un `turn_id` viejo para evitar que respuestas tardías
    /// pisen el turno activo (#41121).
    pub fn apply_event(&mut self, event: UiEvent) -> bool {
        match event {
            UiEvent::TurnStarted {
                turn_id,
                question,
                heard,
            } => {
                if turn_id < self.active_turn.turn_id
                    || (turn_id == self.active_turn.turn_id
                        && !self.active_turn.question.is_empty())
                    || matches!(
                        self.status,
                        SessionStatus::Stopped | SessionStatus::Unavailable
                    )
                {
                    return false;
                }
                self.live_heard.clone_from(&heard);
                let previous = std::mem::replace(
                    &mut self.active_turn,
                    Turn {
                        question,
                        heard,
                        ..Turn::empty(turn_id)
                    },
                );
                if !previous.question.is_empty() {
                    self.history.push_back(previous);
                }
                if self.history.len() == HISTORY_LIMIT {
                    self.history.pop_front();
                }
                self.history_index = None;
                self.streaming = true;
                if self.status != SessionStatus::Paused {
                    self.status = SessionStatus::Streaming;
                }
                true
            }
            UiEvent::AnswerDelta { turn_id, chunk } => {
                if turn_id != self.active_turn.turn_id {
                    return false;
                }
                self.active_turn.answer.push_str(&chunk);
                self.streaming = true;
                true
            }
            UiEvent::IdeasUpdated { turn_id, ideas } => {
                if turn_id != self.active_turn.turn_id {
                    return false;
                }
                self.active_turn.ideas = ideas;
                true
            }
            UiEvent::DetailsDelta { turn_id, chunk } => {
                if turn_id != self.active_turn.turn_id {
                    return false;
                }
                self.active_turn.details.push_str(&chunk);
                true
            }
            UiEvent::HeardUpdated { text } => {
                self.live_heard = text;
                true
            }
            UiEvent::TurnCompleted { turn_id } => {
                if turn_id != self.active_turn.turn_id || !self.streaming {
                    return false;
                }
                self.finish_turn();
                true
            }
            UiEvent::TurnFailed { turn_id, reason } => {
                if turn_id != self.active_turn.turn_id || !self.streaming {
                    return false;
                }
                self.finish_turn();
                self.status_detail = Some(reason);
                true
            }
            UiEvent::SpeechSegment(_) => false,
            UiEvent::SubjectsLoaded(subjects) => {
                self.subjects = subjects;
                true
            }
            UiEvent::SubjectSelected(subject) => {
                self.selected_subject = Some(subject);
                true
            }
            UiEvent::TtsStateChanged(state) => {
                self.speaking = state == TtsState::Speaking;
                if let TtsState::Failed(detail) = state {
                    self.status_detail = Some(detail);
                }
                true
            }
            UiEvent::StatusChanged(status) => {
                if self.status == SessionStatus::Stopped && status != SessionStatus::Stopped {
                    return false;
                }
                self.set_status(if status == SessionStatus::Listening && self.streaming {
                    SessionStatus::Streaming
                } else {
                    status
                });
                true
            }
            UiEvent::StatusNotice { status, detail } => {
                if let Some(status) = status
                    && self.status != SessionStatus::Stopped
                {
                    self.set_status(status);
                }
                self.status_detail = Some(detail);
                true
            }
        }
    }

    pub fn toggle_pause(&mut self) {
        self.status = match self.status {
            SessionStatus::Paused => {
                if self.streaming {
                    SessionStatus::Streaming
                } else {
                    SessionStatus::Listening
                }
            }
            SessionStatus::Listening | SessionStatus::Streaming => SessionStatus::Paused,
            SessionStatus::Starting | SessionStatus::Stopped | SessionStatus::Unavailable => {
                self.status
            }
        };
    }

    pub fn stop(&mut self) {
        self.set_status(SessionStatus::Stopped);
    }

    pub fn start(&mut self) {
        if !matches!(self.status, SessionStatus::Stopped | SessionStatus::Unavailable) { return; }
        let previous = std::mem::replace(&mut self.active_turn, Turn::empty(0));
        if !previous.question.is_empty() {
            self.history.push_back(previous);
            if self.history.len() > HISTORY_LIMIT { self.history.pop_front(); }
            self.history_index = self.history.len().checked_sub(1);
        }
        self.streaming = false;
        self.status_detail = None;
        self.status = SessionStatus::Starting;
    }

    pub fn all_turns(&self) -> Vec<&Turn> {
        let mut turns: Vec<&Turn> = self.history.iter().collect();
        if !self.active_turn.question.is_empty() { turns.push(&self.active_turn); }
        turns
    }

    pub fn dismiss_notice(&mut self) {
        self.status_detail = None;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ignores_stale_turn_events() {
        let mut state = ResolverState::new(Turn::empty(2), SessionStatus::Listening);
        state.apply_event(UiEvent::TurnStarted {
            turn_id: 2,
            question: "Pregunta actual".into(),
            heard: "pregunta actual".into(),
        });

        let applied_old = state.apply_event(UiEvent::AnswerDelta {
            turn_id: 1,
            chunk: "respuesta vieja".into(),
        });
        assert!(!applied_old);
        assert!(state.active_turn.answer.is_empty());

        let applied_new = state.apply_event(UiEvent::AnswerDelta {
            turn_id: 2,
            chunk: "respuesta actual".into(),
        });
        assert!(applied_new);
        assert_eq!(state.active_turn.answer, "respuesta actual");
    }

    #[test]
    fn pause_and_stop_transitions() {
        let mut state = ResolverState::new(Turn::empty(1), SessionStatus::Listening);
        state.toggle_pause();
        assert_eq!(state.status, SessionStatus::Paused);
        state.toggle_pause();
        assert_eq!(state.status, SessionStatus::Listening);
        state.stop();
        assert_eq!(state.status, SessionStatus::Stopped);
        state.toggle_pause();
        assert_eq!(state.status, SessionStatus::Stopped);
    }

    #[test]
    fn navigates_the_last_twenty_turns_without_mutating_live_content() {
        let mut state = ResolverState::new(Turn::empty(0), SessionStatus::Listening);
        assert_eq!(state.history_position(), (0, 0));
        for turn_id in 1..=21 {
            assert!(state.apply_event(UiEvent::TurnStarted {
                turn_id,
                question: format!("Pregunta {turn_id}"),
                heard: format!("Audio {turn_id}"),
            }));
            assert!(state.apply_event(UiEvent::AnswerDelta {
                turn_id,
                chunk: format!("Respuesta {turn_id}"),
            }));
            assert!(state.apply_event(UiEvent::TurnCompleted { turn_id }));
        }
        assert_eq!(state.history_position(), (20, 20));
        state.show_history_position(1);
        assert_eq!(state.history_position(), (1, 20));
        assert_eq!(state.displayed_turn().answer, "Respuesta 2");
        state.apply_event(UiEvent::HeardUpdated {
            text: "Audio en vivo".into(),
        });
        assert_eq!(state.displayed_heard(), "Audio 2");
        state.show_history_position(20);
        assert_eq!(state.displayed_turn().answer, "Respuesta 21");
        assert_eq!(state.displayed_heard(), "Audio en vivo");
        state.show_history_position(1);
        assert!(state.apply_event(UiEvent::TurnStarted {
            turn_id: 22,
            question: "Pregunta 22".into(),
            heard: "Audio 22".into(),
        }));
        assert_eq!(state.history_position(), (20, 20));
        assert_eq!(state.displayed_turn().turn_id, 22);
    }

    #[test]
    fn speech_failure_clears_playback_and_can_be_dismissed() {
        let mut state = ResolverState::new(Turn::empty(0), SessionStatus::Listening);
        state.apply_event(UiEvent::TtsStateChanged(TtsState::Speaking));
        assert!(state.speaking);
        state.apply_event(UiEvent::TtsStateChanged(TtsState::Failed("Sin voz".into())));
        assert!(!state.speaking);
        assert_eq!(state.status_detail.as_deref(), Some("Sin voz"));
        state.dismiss_notice();
        assert!(state.status_detail.is_none());
        assert_eq!(state.status, SessionStatus::Listening);
    }

    #[test]
    fn applies_heard_and_status_events() {
        let mut state = ResolverState::new(Turn::empty(1), SessionStatus::Listening);
        assert!(state.apply_event(UiEvent::HeardUpdated {
            text: "texto escuchado".into(),
        }));
        assert_eq!(state.displayed_heard(), "texto escuchado");
        assert!(state.apply_event(UiEvent::StatusChanged(SessionStatus::Stopped)));
        assert_eq!(state.status, SessionStatus::Stopped);
    }
}
