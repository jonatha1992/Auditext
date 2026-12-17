mod persistence;
mod sim_view;
mod view;

use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};

use crossbeam_channel::{Receiver, Sender, bounded};
use eframe::egui;

use crate::audio::sources::{self, AudioChoices, AudioPicker, Source};
use crate::domain::events::{AppCommand, UiEvent, command_channel, event_channel};
use crate::domain::turn::{ResolverState, SessionStatus, Turn};
use crate::interview::Preparation;
use crate::interview::mic::DictationJob;
use crate::interview::session::Transcript;
use crate::interview::simulation::{
    SimState, SimulationSession, SimulationType, generate_with_chain,
};
use crate::rag::{SubjectRef, catalog::{DEFAULT_PROFILE, local_subjects}};
use crate::stt::session::{AudioSource, find_dotenv_path, spawn_session};
use super::tokens::Palette;

struct LiveInterview {
    commands: Sender<AppCommand>,
    events: Receiver<UiEvent>,
    worker: JoinHandle<()>,
    transcript: Transcript,
}

enum SimOutcome {
    Session(Result<SimulationSession, (SimulationSession, String)>),
    Hint(Result<String, String>),
}

type SaveResult = Result<(), Box<(Transcript, String)>>;

pub struct InterviewScreen {
    pub(super) preparation: Preparation,
    pub(super) sim_type: SimulationType,
    pub(super) sim_max_questions: usize,
    pub(super) sim: Option<SimulationSession>,
    pub(super) sim_input: String,
    pub(super) sim_hint: Option<String>,
    sim_pending: Option<Receiver<SimOutcome>>,
    pub(super) dictation: Option<DictationJob>,
    replay: Option<AudioSource>,
    pub(super) subjects: Vec<SubjectRef>,
    catalog: Option<Receiver<Vec<SubjectRef>>>,
    catalog_requested: bool,
    pub(super) sources: Vec<Source>,
    pub(super) source_refresh: Option<Receiver<Result<Vec<Source>, String>>>,
    live: Option<LiveInterview>,
    pub(super) saving: Option<JoinHandle<SaveResult>>,
    pub(super) unsaved: Option<Transcript>,
    pub(super) coach: ResolverState,
    pub(super) notice: Option<String>,
}

impl Default for InterviewScreen {
    fn default() -> Self {
        Self {
            preparation: Preparation::default(),
            sim_type: SimulationType::Interview,
            sim_max_questions: 6,
            sim: None,
            sim_input: String::new(),
            sim_hint: None,
            sim_pending: None,
            dictation: None,
            replay: None,
            subjects: Vec::new(),
            catalog: None,
            catalog_requested: false,
            sources: vec![Source::Default],
            source_refresh: None,
            live: None,
            saving: None,
            unsaved: None,
            coach: ResolverState::new(Turn::empty(0), SessionStatus::Stopped),
            notice: None,
        }
    }
}

impl InterviewScreen {
    pub fn set_replay(&mut self, replay: Option<AudioSource>) {
        self.replay = replay;
    }

    pub fn render(&mut self, ctx: &egui::Context, palette: Palette, live_busy: bool, resolver_busy: bool) {
        if self.replay.is_some() && !live_busy && !resolver_busy {
            self.start_live(ctx);
        }
        if self.live.is_none() && self.sim.is_none() && !self.catalog_requested && self.coach.active_turn.question.is_empty() {
            self.catalog_requested = true;
            let (tx, rx) = bounded(1);
            let wake = ctx.clone();
            thread::spawn(move || {
                let subjects = local_subjects(DEFAULT_PROFILE, None);
                let _ = tx.send(subjects);
                wake.request_repaint();
            });
            self.catalog = Some(rx);
        }
        view::render(self, ctx, palette, live_busy, resolver_busy);
    }

    pub(super) fn refresh_audio(&mut self, ctx: &egui::Context) {
        let (tx, rx) = bounded(1);
        let wake = ctx.clone();
        thread::spawn(move || {
            let _ = tx.send(sources::discover());
            wake.request_repaint();
        });
        self.source_refresh = Some(rx);
    }

    pub(super) fn start_live(&mut self, ctx: &egui::Context) {
        let replay = self.replay.take();
        let transcript = match Transcript::new("Entrevista", &self.preparation.role) {
            Ok(transcript) => transcript,
            Err(err) => {
                self.notice = Some(err);
                return;
            }
        };
        self.notice = None;
        self.coach = ResolverState::new(Turn::empty(0), SessionStatus::Starting);
        let (commands, cmd_rx) = command_channel();
        let (event_tx, events) = event_channel();
        let source = replay.unwrap_or_else(|| {
            let selected = self.preparation.audio.clone();
            let picker = AudioPicker(Arc::new(Mutex::new(AudioChoices {
                available: Arc::from([selected.clone()]),
                selected,
            })));
            AudioSource::Loopback(picker)
        });
        let wake = ctx.clone();
        let worker = spawn_session(source, event_tx, cmd_rx, Some(self.preparation.clone()), move || wake.request_repaint());
        self.live = Some(LiveInterview { commands, events, worker, transcript });
    }

    pub(super) fn start_simulation(&mut self, ctx: &egui::Context) {
        self.notice = None;
        self.sim_input.clear();
        self.sim_hint = None;
        let material = self.preparation.load_material().ok().flatten();
        let query = if self.preparation.role.trim().is_empty() { &self.preparation.notes } else { &self.preparation.role };
        let context = self.preparation.context(material.as_ref(), query);
        let mut session = SimulationSession::new(context, self.sim_max_questions, self.sim_type);
        let (tx, rx) = bounded(1);
        let wake = ctx.clone();
        thread::spawn(move || {
            let dotenv = find_dotenv_path();
            let mut generate = |p: &str| generate_with_chain(dotenv.as_deref(), p);
            let res = match session.start(&mut generate) {
                Ok(_) => Ok(session),
                Err(err) => Err((session, err)),
            };
            let _ = tx.send(SimOutcome::Session(res));
            wake.request_repaint();
        });
        self.sim_pending = Some(rx);
    }

    pub(super) fn submit_simulation_answer(&mut self, ctx: &egui::Context) {
        let clean = self.sim_input.trim().to_owned();
        if clean.is_empty() {
            self.notice = Some("Respondé primero antes de avanzar al siguiente turno.".into());
            return;
        }
        let Some(mut session) = self.sim.take() else { return };
        self.notice = None;
        self.sim_hint = None;
        self.sim_input.clear();
        let (tx, rx) = bounded(1);
        let wake = ctx.clone();
        thread::spawn(move || {
            let dotenv = find_dotenv_path();
            let mut generate = |p: &str| generate_with_chain(dotenv.as_deref(), p);
            let res = match session.submit_answer(&clean, &mut generate) {
                Ok(_) => Ok(session),
                Err(err) => Err((session, err)),
            };
            let _ = tx.send(SimOutcome::Session(res));
            wake.request_repaint();
        });
        self.sim_pending = Some(rx);
    }

    pub(super) fn skip_simulation_question(&mut self, ctx: &egui::Context) {
        let Some(mut session) = self.sim.take() else { return };
        self.notice = None;
        self.sim_hint = None;
        let (tx, rx) = bounded(1);
        let wake = ctx.clone();
        thread::spawn(move || {
            let dotenv = find_dotenv_path();
            let mut generate = |p: &str| generate_with_chain(dotenv.as_deref(), p);
            let res = match session.skip_mastered_question(&mut generate) {
                Ok(_) => Ok(session),
                Err(err) => Err((session, err)),
            };
            let _ = tx.send(SimOutcome::Session(res));
            wake.request_repaint();
        });
        self.sim_pending = Some(rx);
    }

    pub(super) fn request_hint(&mut self, ctx: &egui::Context) {
        let Some(session) = &self.sim else { return };
        if session.state != SimState::WaitingAnswer {
            return;
        }
        let context = session.context.clone();
        let history = session.history.clone();
        let sim_type = session.sim_type;
        let max_q = session.max_questions;
        let (tx, rx) = bounded(1);
        let wake = ctx.clone();
        thread::spawn(move || {
            let mut probe = SimulationSession::new(context, max_q, sim_type);
            probe.state = SimState::WaitingAnswer;
            probe.history = history;
            let dotenv = find_dotenv_path();
            let mut generate = |p: &str| generate_with_chain(dotenv.as_deref(), p);
            let _ = tx.send(SimOutcome::Hint(probe.hint(&mut generate)));
            wake.request_repaint();
        });
        self.sim_pending = Some(rx);
    }

    pub(super) fn toggle_dictation(&mut self, ctx: &egui::Context) {
        if let Some(job) = &self.dictation {
            job.stop();
            self.notice = Some("Transcribiendo dictado con Vosk…".into());
            return;
        }
        self.notice = Some("Grabando respuesta por micrófono…".into());
        let wake = ctx.clone();
        self.dictation = Some(DictationJob::start(move || wake.request_repaint()));
    }

    pub(super) fn save_simulation(&mut self, ctx: &egui::Context) {
        let Some(sim) = &self.sim else { return };
        let mut transcript = match Transcript::new("Simulacro", &self.preparation.role) {
            Ok(t) => t,
            Err(err) => {
                self.notice = Some(err);
                return;
            }
        };
        if let Err(err) = transcript.append(&sim.format_transcript()) {
            self.notice = Some(err);
            return;
        }
        self.save(Some(ctx), transcript);
    }

    pub(super) fn reset_simulation(&mut self) {
        if let Some(mut job) = self.dictation.take() {
            job.shutdown();
        }
        self.sim = None;
        self.sim_pending = None;
        self.sim_hint = None;
        self.sim_input.clear();
        self.notice = None;
    }

    pub fn drain(&mut self, ctx: &egui::Context) -> bool {
        if let Some(subjects) = self.catalog.as_ref().and_then(|rx| rx.try_recv().ok()) {
            self.subjects = subjects;
            self.catalog = None;
        }
        if let Some(result) = self.source_refresh.as_ref().and_then(|rx| rx.try_recv().ok()) {
            self.source_refresh = None;
            match result {
                Ok(sources) => self.sources = sources,
                Err(err) => self.notice = Some(err),
            }
        }
        if let Some(job) = &mut self.dictation && let Some(outcome) = job.try_finish() {
            self.dictation = None;
            match outcome {
                Ok(text) => {
                    if !self.sim_input.trim().is_empty() {
                        self.sim_input.push(' ');
                    }
                    self.sim_input.push_str(&text);
                    self.notice = None;
                }
                Err(err) => self.notice = Some(err),
            }
        }
        if let Some(rx) = &self.sim_pending && let Ok(outcome) = rx.try_recv() {
            self.sim_pending = None;
            match outcome {
                SimOutcome::Session(Ok(session)) => self.sim = Some(session),
                SimOutcome::Session(Err((session, err))) => {
                    if !session.history.is_empty() {
                        self.sim = Some(session);
                    }
                    self.notice = Some(err);
                }
                SimOutcome::Hint(Ok(hint)) => self.sim_hint = Some(hint),
                SimOutcome::Hint(Err(err)) => self.notice = Some(err),
            }
        }
        if self.saving.as_ref().is_some_and(|job| job.is_finished()) {
            self.finish_save();
        }
        let Some(live) = &mut self.live else { return false };
        let mut completed = false;
        for event in live.events.try_iter() {
            let text = if let UiEvent::SpeechSegment(segment) = event {
                Some(format!("Escuchado: {segment}"))
            } else {
                let finished = matches!(event, UiEvent::TurnCompleted { .. });
                if self.coach.apply_event(event) && finished {
                    completed = true;
                    let turn = &self.coach.active_turn;
                    Some(format!("Pregunta: {}\nSugerencia: {}{}{}", turn.question, turn.answer,
                        if turn.details.is_empty() { "" } else { "\nDetalles: " }, turn.details))
                } else {
                    None
                }
            };
            if let Some(text) = text && let Err(err) = live.transcript.append(&text) {
                self.notice = Some(err);
            }
        }
        if live.worker.is_finished() || matches!(self.coach.status, SessionStatus::Stopped | SessionStatus::Unavailable) {
            self.close_live(Some(ctx));
        }
        completed
    }

    fn close_live(&mut self, ctx: Option<&egui::Context>) {
        if let Some(live) = self.live.take() {
            if live.worker.join().is_err() {
                self.notice = Some("Se interrumpió la sesión de audio.".into());
            }
            self.save(ctx, live.transcript);
        }
    }

    pub fn stop(&self) {
        if let Some(live) = &self.live {
            let _ = live.commands.send(AppCommand::Stop);
        }
    }

    pub fn is_active(&self) -> bool {
        self.live.is_some() || self.dictation.is_some()
    }

    pub fn shutdown(&mut self) {
        self.stop();
        if let Some(mut job) = self.dictation.take() {
            job.shutdown();
        }
        self.close_live(None);
        self.finish_save();
        if let Some(err) = &self.notice && self.unsaved.is_some() {
            eprintln!("[entrevista] {err}");
        }
    }
}

#[cfg(test)]
mod tests;

