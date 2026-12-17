//! Canales y eventos entre worker de sesión, TTS y UI (`UiEvent`, `AppCommand`).

use crossbeam_channel::{Receiver, Sender, unbounded};

use crate::rag::SubjectRef;

use super::turn::SessionStatus;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum TtsState {
    Idle,
    Speaking,
    Failed(String),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UiEvent {
    TurnStarted {
        turn_id: u64,
        question: String,
        heard: String,
    },
    AnswerDelta {
        turn_id: u64,
        chunk: String,
    },
    IdeasUpdated {
        turn_id: u64,
        ideas: Vec<String>,
    },
    DetailsDelta {
        turn_id: u64,
        chunk: String,
    },
    HeardUpdated {
        text: String,
    },
    TurnCompleted {
        turn_id: u64,
    },
    TurnFailed {
        turn_id: u64,
        reason: String,
    },
    SpeechSegment(String),
    SubjectsLoaded(Vec<SubjectRef>),
    SubjectSelected(SubjectRef),
    TtsStateChanged(TtsState),
    StatusChanged(SessionStatus),
    StatusNotice {
        status: Option<SessionStatus>,
        detail: String,
    },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum AppCommand {
    TogglePause,
    Stop,
    SelectSubject(String),
    ReloadSubjects,
    RefreshAudioSources,
    SelectAudioSource(crate::audio::sources::Source),
}

pub fn event_channel() -> (Sender<UiEvent>, Receiver<UiEvent>) {
    unbounded()
}

pub fn command_channel() -> (Sender<AppCommand>, Receiver<AppCommand>) {
    unbounded()
}
