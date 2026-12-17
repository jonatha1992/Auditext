//! Estado y coordinación de la pantalla En vivo.

pub mod view;

use std::path::PathBuf;
use std::process::Command;
use std::time::{Duration, Instant};

use crossbeam_channel::TryRecvError;
use eframe::egui;

use crate::audio::sources::{AudioPicker, Source, discover};
use crate::history::database_path;
use crate::live::buffer::TranscriptBuffer;
use crate::live::session::{
    LiveAudioInput, LiveCommand, LiveEvent, LiveSessionHandle, LiveStatus, spawn_live_transcription,
};
use crate::live::storage::{
    LiveSessionRecord, default_output_dir, default_session_name, save_session,
};

pub struct LiveScreenState {
    pub status: LiveStatus,
    pub buffer: TranscriptBuffer,
    pub save_txt: bool,
    pub output_dir: PathBuf,
    pub notice: Option<(String, bool)>,
    pub audio_picker: Option<AudioPicker>,
    session: Option<LiveSessionHandle>,
    elapsed_accum: Duration,
    running_since: Option<Instant>,
    pending_pcm: Option<(PathBuf, Option<u64>)>,
    session_saved: bool,
    stopping: bool,
    db_path: PathBuf,
}

impl LiveScreenState {
    pub fn new(
        audio_picker: Option<AudioPicker>,
        pending_pcm: Option<(PathBuf, Option<u64>)>,
    ) -> Self {
        let buffer = TranscriptBuffer::new().expect("no se pudo crear archivo temporal de transcripción");
        Self {
            status: LiveStatus::Idle,
            buffer,
            save_txt: true,
            output_dir: default_output_dir(),
            notice: None,
            audio_picker,
            session: None,
            elapsed_accum: Duration::ZERO,
            running_since: None,
            pending_pcm,
            session_saved: false,
            stopping: false,
            db_path: database_path(),
        }
    }

    pub fn is_active(&self) -> bool {
        self.status.is_active() || self.stopping
    }

    pub fn is_stopping(&self) -> bool {
        self.stopping
    }

    pub fn elapsed_secs(&self) -> u64 {
        let live = self.running_since.map_or(Duration::ZERO, |t| t.elapsed());
        (self.elapsed_accum + live).as_secs()
    }

    pub fn maybe_autostart(&mut self, ctx: &egui::Context) {
        if self.pending_pcm.is_some() && self.session.is_none() && self.status == LiveStatus::Idle {
            self.start(ctx);
        }
    }

    pub fn start(&mut self, ctx: &egui::Context) {
        if self.is_active() {
            return;
        }
        if let Err(err) = self.buffer.clear() {
            self.notice = Some((format!("No se pudo preparar el buffer: {err}"), true));
            return;
        }
        self.elapsed_accum = Duration::ZERO;
        self.running_since = None;
        self.notice = None;
        self.session_saved = false;
        self.stopping = false;

        let input = if let Some((path, duration_secs)) = self.pending_pcm.take() {
            LiveAudioInput::SyntheticPcm {
                path,
                duration_secs,
            }
        } else {
            let picker = self
                .audio_picker
                .get_or_insert_with(AudioPicker::default)
                .clone();
            LiveAudioInput::Loopback(picker)
        };

        let wake_ctx = ctx.clone();
        self.status = LiveStatus::Starting;
        self.session = Some(spawn_live_transcription(input, move || {
            wake_ctx.request_repaint();
        }));
    }

    pub fn toggle_pause(&mut self) {
        let Some(session) = &self.session else {
            return;
        };
        if !matches!(self.status, LiveStatus::Listening | LiveStatus::Paused) {
            return;
        }
        if session.send(LiveCommand::TogglePause) {
            if self.status == LiveStatus::Paused {
                self.status = LiveStatus::Listening;
                self.running_since = Some(Instant::now());
            } else {
                self.pause_timer();
                self.status = LiveStatus::Paused;
            }
        }
    }

    pub fn stop_and_save(&mut self) {
        if self.stopping {
            return;
        }
        if let Some(session) = &self.session {
            if !session.send(LiveCommand::Stop) {
                self.notice = Some(("No se pudo detener la captura en vivo.".into(), true));
            }
            self.pause_timer();
            self.stopping = true;
            return;
        }
        self.pause_timer();
        self.status = LiveStatus::Stopped;
        self.persist_if_needed();
    }

    pub fn shutdown(&mut self) {
        if let Some(session) = self.session.take()
            && !session.send(LiveCommand::Stop)
        {
            self.notice = Some(("No se pudo detener la captura en vivo.".into(), true));
        }
        self.stopping = false;
        self.pause_timer();
    }

    pub fn clear(&mut self) {
        if self.is_active() {
            return;
        }
        if let Err(err) = self.buffer.clear() {
            self.notice = Some((format!("No se pudo limpiar la transcripción: {err}"), true));
            return;
        }
        self.elapsed_accum = Duration::ZERO;
        self.running_since = None;
        self.notice = None;
        self.session_saved = false;
        self.stopping = false;
        if self.status == LiveStatus::Stopped {
            self.status = LiveStatus::Idle;
        }
    }

    pub fn refresh_sources(&mut self) {
        if let Some(session) = &self.session {
            let _ = session.send(LiveCommand::RefreshAudioSources);
            return;
        }
        if let Some(picker) = &self.audio_picker {
            match discover() {
                Ok(sources) => {
                    picker.0.lock().expect("selector de audio").available = sources.into();
                }
                Err(err) => self.notice = Some((err, true)),
            }
        }
    }

    pub fn select_source(&mut self, source: Source) {
        if let Some(picker) = &self.audio_picker {
            picker.0.lock().expect("selector de audio").selected = source.clone();
        }
        if let Some(session) = &self.session {
            let _ = session.send(LiveCommand::SelectAudioSource(source));
        }
    }

    pub fn open_output_folder(&mut self) {
        if let Err(err) = std::fs::create_dir_all(&self.output_dir) {
            self.notice = Some((format!("No se pudo crear la carpeta: {err}"), true));
            return;
        }
        let result = Command::new("explorer").arg(&self.output_dir).spawn();
        if let Err(err) = result {
            self.notice = Some((format!("No se pudo abrir la carpeta: {err}"), true));
        }
    }

    /// Drena eventos del worker. Devuelve `true` cuando terminó la corrida
    /// y ya quedó persistida en la base de datos.
    pub fn drain_events(&mut self) -> bool {
        let mut audio_ended = false;
        let mut notice_ended = false;
        let mut events = Vec::new();
        let mut disconnected = false;
        if let Some(session) = &self.session {
            loop {
                match session.try_recv() {
                    Ok(ev) => events.push(ev),
                    Err(TryRecvError::Empty) => break,
                    Err(TryRecvError::Disconnected) => {
                        disconnected = true;
                        break;
                    }
                }
            }
        }
        for ev in events {
            match ev {
                LiveEvent::StatusChanged(status) => {
                    self.status = status;
                    match status {
                        LiveStatus::Listening => {
                            if self.running_since.is_none() {
                                self.running_since = Some(Instant::now());
                            }
                        }
                        LiveStatus::Paused | LiveStatus::Stopped | LiveStatus::Unavailable => {
                            self.pause_timer();
                        }
                        LiveStatus::Idle | LiveStatus::Starting => {}
                    }
                }
                LiveEvent::Partial(text) => {
                    self.buffer.set_partial(&text);
                }
                LiveEvent::Final(text) => {
                    if let Err(err) = self.buffer.push_final(&text) {
                        self.notice = Some((format!("Error escribiendo buffer en disco: {err}"), true));
                    }
                }
                LiveEvent::Notice { status, detail } => {
                    if let Some(next) = status {
                        self.status = next;
                        if matches!(next, LiveStatus::Stopped | LiveStatus::Unavailable) {
                            self.pause_timer();
                            notice_ended = true;
                        }
                    }
                    self.notice = Some((detail, true));
                }
                LiveEvent::AudioEnded => {
                    audio_ended = true;
                }
            }
        }
        if !(audio_ended || disconnected) || self.session.is_none() {
            return false;
        }
        let was_stopping = self.stopping;
        self.session = None;
        self.stopping = false;
        self.pause_timer();
        if audio_ended || was_stopping {
            self.status = LiveStatus::Stopped;
        } else if self.status != LiveStatus::Unavailable {
            self.status = LiveStatus::Unavailable;
        }
        if disconnected && !was_stopping && !audio_ended && !notice_ended {
            self.notice = Some(("La captura en vivo se interrumpió inesperadamente.".into(), true));
        }
        self.persist_if_needed();
        true
    }

    fn pause_timer(&mut self) {
        if let Some(since) = self.running_since.take() {
            self.elapsed_accum += since.elapsed();
        }
    }

    fn persist_if_needed(&mut self) {
        if self.session_saved || self.buffer.is_empty() {
            return;
        }
        let full_text = match self.buffer.read_full_text(true) {
            Ok(text) => text,
            Err(err) => {
                self.notice = Some((format!("No se pudo leer la transcripción completa: {err}"), true));
                return;
            }
        };
        if full_text.trim().is_empty() {
            return;
        }
        self.buffer.clear_partial();
        let record = LiveSessionRecord {
            file_name: default_session_name(),
            duration_secs: self.elapsed_secs(),
            transcription: full_text,
            language: "es".into(),
            save_txt: self.save_txt,
            output_dir: self.output_dir.clone(),
        };
        match save_session(&self.db_path, &record) {
            Ok(saved) => {
                self.session_saved = true;
                let msg = match saved.txt_path {
                    Some(path) => format!("Sesión guardada en historial y {}", path.display()),
                    None => format!("Sesión '{}' guardada en historial.", saved.file_name),
                };
                self.notice = Some((msg, false));
            }
            Err(err) => {
                self.notice = Some((err, true));
            }
        }
    }
}

#[cfg(test)]
mod tests;
