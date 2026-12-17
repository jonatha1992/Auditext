//! Control de ciclo de vida (iniciar, detener, guardar) de la sesión de Resolver.

use eframe::egui;

use crate::domain::events::{AppCommand, UiEvent, command_channel, event_channel};
use crate::history::HistoryWriter;
use crate::stt::session::{AudioSource, spawn_live_session};

use super::app::ResolverApp;

impl ResolverApp {
    pub(super) fn is_capture_busy(&self) -> bool {
        self.live.is_active() || self.interview.is_active()
    }

    pub(super) fn stop_resolver_session(&mut self) {
        self.tts.stop();
        self.state.stop();
        let _ = self.cmd_tx.send(AppCommand::Stop);
        self.session_event_rx = None;
    }

    pub fn start_resolver_session(&mut self, ctx: &egui::Context) -> bool {
        if self.is_capture_busy() {
            self.state.status_detail = Some(
                "Detené la captura activa en En vivo o Entrevista antes de iniciar Resolver.".into(),
            );
            return false;
        }
        let Some(source) = self
            .resolver_source
            .clone()
            .or_else(|| self.audio_picker.clone().map(AudioSource::Loopback))
        else {
            self.state.status_detail = Some("No hay fuente de audio configurada.".into());
            return false;
        };
        if self.history_writer.is_none() {
            let db = crate::history::database_path();
            if self.state.history_position().1 == 0
                && let Ok(turns) = crate::history::load(&db)
            {
                self.state.preload_history(turns);
            }
            let ev_tx = self.event_tx.clone();
            let wake = ctx.clone();
            match HistoryWriter::spawn(db, move |detail| {
                if ev_tx.send(UiEvent::StatusNotice { status: None, detail }).is_ok() {
                    wake.request_repaint();
                }
            }) {
                Ok(writer) => self.history_writer = Some(writer),
                Err(err) => {
                    eprintln!("[historial] Error iniciando el guardado: {err}");
                    self.state.status_detail =
                        Some("No se pudo iniciar el guardado del historial.".into());
                }
            }
        }
        self.state.start();
        let (session_tx, session_rx) = event_channel();
        let (cmd_tx, cmd_rx) = command_channel();
        self.session_event_rx = Some(session_rx);
        self.cmd_tx = cmd_tx;
        let wake_ctx = ctx.clone();
        spawn_live_session(source, session_tx, cmd_rx, move || {
            wake_ctx.request_repaint();
        });
        true
    }

    pub(super) fn save_resolver_session(&mut self) {
        let turns = self.state.all_turns();
        let subject = self.state.selected_subject.as_ref().map(|s| s.title.as_str());
        let out_dir = crate::live::storage::default_output_dir();
        match crate::history::save_resolver_session(
            &crate::history::database_path(),
            &out_dir,
            subject,
            &turns,
        ) {
            Ok(saved) => {
                let msg = match saved.txt_path {
                    Some(path) => format!("Sesión guardada en historial y {}", path.display()),
                    None => format!("Sesión '{}' guardada en historial.", saved.file_name),
                };
                self.state.status_detail = Some(msg);
            }
            Err(err) => self.state.status_detail = Some(err),
        }
    }
}
