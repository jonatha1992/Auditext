use std::thread;

use eframe::egui;

use crate::domain::turn::{ResolverState, SessionStatus, Turn};
use crate::interview::session::Transcript;

use super::InterviewScreen;

impl InterviewScreen {
    pub(super) fn save(&mut self, ctx: Option<&egui::Context>, mut transcript: Transcript) {
        if !transcript.has_text() {
            return;
        }
        let wake = ctx.cloned();
        self.saving = Some(thread::spawn(move || {
            let result = transcript.save().map_err(|err| Box::new((transcript, err)));
            if let Some(wake) = wake {
                wake.request_repaint();
            }
            result
        }));
    }

    pub(super) fn finish_save(&mut self) {
        let Some(job) = self.saving.take() else { return };
        match job.join() {
            Ok(Ok(())) => self.notice = Some("Sesión guardada en Historial.".into()),
            Ok(Err(boxed)) => {
                self.unsaved = Some(boxed.0);
                self.notice = Some(boxed.1);
            }
            Err(_) => self.notice = Some("Se interrumpió el guardado de la sesión.".into()),
        }
    }

    pub(super) fn can_start_new_session(&self) -> bool {
        self.saving.is_none() && self.unsaved.is_none()
    }

    pub(super) fn discard_unsaved(&mut self) {
        self.unsaved = None;
        self.notice = None;
        self.coach = ResolverState::new(Turn::empty(0), SessionStatus::Stopped);
    }
}
