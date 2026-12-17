//! Pruebas del controlador TTS y cola de lectura.

use std::sync::atomic::Ordering;
use std::time::{Duration, Instant};

use crossbeam_channel::{Sender, bounded};

use super::*;
use crate::domain::events::event_channel;

const WAIT: Duration = Duration::from_secs(2);

struct SilentVoice {
    started: Sender<String>,
    wait_for_stop: bool,
}

impl SpeechBackend for SilentVoice {
    fn speak(&self, text: &str, cancelled: &AtomicBool) -> Result<(), String> {
        self.started
            .send(text.into())
            .map_err(|err| err.to_string())?;
        if self.wait_for_stop {
            let deadline = Instant::now() + WAIT;
            while !cancelled.load(Ordering::Acquire) {
                if Instant::now() >= deadline {
                    return Err("No se recibió la cancelación".into());
                }
                thread::sleep(Duration::from_millis(1));
            }
        }
        Ok(())
    }
}

#[test]
fn only_starts_for_text_and_can_stop_and_restart() {
    let (events, rx) = event_channel();
    let (wake_tx, wake_rx) = crossbeam_channel::unbounded();
    let mut tts = TtsController::new(events, move || wake_tx.send(()).unwrap());
    let (started, actual) = bounded(1);
    tts.speak_with::<SilentVoice>("  ".into(), || panic!("Texto vacío"));
    assert!(rx.is_empty());
    let first = started.clone();
    tts.speak_with("Primera respuesta".into(), move || {
        Ok(SilentVoice {
            started: first,
            wait_for_stop: true,
        })
    });
    assert!(matches!(
        rx.recv_timeout(WAIT),
        Ok(UiEvent::TtsStateChanged(TtsState::Speaking))
    ));
    assert_eq!(actual.recv_timeout(WAIT).unwrap(), "Primera respuesta");
    tts.speak_with::<SilentVoice>("No encolar".into(), || panic!("Lectura simultánea"));
    tts.stop();
    assert!(matches!(
        rx.recv_timeout(WAIT),
        Ok(UiEvent::TtsStateChanged(TtsState::Idle))
    ));
    tts.finish();
    tts.speak_with("Segunda respuesta".into(), move || {
        Ok(SilentVoice {
            started,
            wait_for_stop: false,
        })
    });
    assert!(matches!(
        rx.recv_timeout(WAIT),
        Ok(UiEvent::TtsStateChanged(TtsState::Speaking))
    ));
    assert_eq!(actual.recv_timeout(WAIT).unwrap(), "Segunda respuesta");
    assert!(matches!(
        rx.recv_timeout(WAIT),
        Ok(UiEvent::TtsStateChanged(TtsState::Idle))
    ));
    for _ in 0..4 {
        wake_rx.recv_timeout(WAIT).unwrap();
    }
    assert!(wake_rx.is_empty());
}

#[test]
fn reports_backend_initialization_error() {
    let (events, rx) = event_channel();
    let mut tts = TtsController::new(events, || {});
    tts.speak_with::<SilentVoice>("Respuesta".into(), || Err("Sin voz en español".into()));
    assert!(matches!(
        rx.recv_timeout(WAIT),
        Ok(UiEvent::TtsStateChanged(TtsState::Speaking))
    ));
    assert!(
        matches!(rx.recv_timeout(WAIT), Ok(UiEvent::TtsStateChanged(TtsState::Failed(message))) if message == "Sin voz en español")
    );
}
