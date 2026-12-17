//! Controlador de síntesis de voz (TTS) en hilo dedicado con cancelación.

mod sapi;
#[cfg(test)]
mod tests;

use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;

use crossbeam_channel::Sender;

use crate::domain::events::{TtsState, UiEvent};

trait SpeechBackend {
    fn speak(&self, text: &str, cancelled: &AtomicBool) -> Result<(), String>;
}

pub struct TtsController {
    event_tx: Sender<UiEvent>,
    wake: Arc<dyn Fn() + Send + Sync>,
    cancelled: Option<Arc<AtomicBool>>,
}

impl TtsController {
    pub fn new(event_tx: Sender<UiEvent>, wake: impl Fn() + Send + Sync + 'static) -> Self {
        Self {
            event_tx,
            wake: Arc::new(wake),
            cancelled: None,
        }
    }

    pub fn speak(&mut self, text: String) {
        self.speak_with(text, sapi::SapiBackend::new);
    }

    fn speak_with<B: SpeechBackend>(
        &mut self,
        text: String,
        factory: impl FnOnce() -> Result<B, String> + Send + 'static,
    ) {
        if self.cancelled.is_some() || text.trim().is_empty() {
            return;
        }
        let cancelled = Arc::new(AtomicBool::new(false));
        self.cancelled = Some(Arc::clone(&cancelled));
        self.emit(TtsState::Speaking);

        let tx = self.event_tx.clone();
        let wake = Arc::clone(&self.wake);
        if let Err(err) = thread::Builder::new().name("resolver-tts".into()).spawn(move || {
            let result = if cancelled.load(Ordering::Acquire) {
                Ok(())
            } else {
                factory().and_then(|backend| backend.speak(&text, &cancelled))
            };
            let state = match result {
                Ok(()) => TtsState::Idle,
                Err(detail) => TtsState::Failed(detail),
            };
            if tx.send(UiEvent::TtsStateChanged(state)).is_ok() {
                wake();
            }
        }) {
            self.emit(TtsState::Failed(format!("No se pudo iniciar la lectura en voz alta: {err}")));
        }
    }

    fn emit(&self, state: TtsState) {
        if self.event_tx.send(UiEvent::TtsStateChanged(state)).is_ok() {
            (self.wake)();
        }
    }

    pub fn stop(&self) {
        if let Some(cancelled) = &self.cancelled {
            cancelled.store(true, Ordering::Release);
        }
    }

    pub fn finish(&mut self) {
        self.cancelled = None;
    }
}

impl Drop for TtsController {
    fn drop(&mut self) {
        self.stop();
    }
}
