//! Pruebas de integración de sesión STT y comandos de la app.

use std::path::Path;
use std::time::{Duration, Instant};

use crate::domain::events::{AppCommand, UiEvent, command_channel, event_channel};
use crate::domain::turn::SessionStatus;

use super::session::{AudioSource, spawn_live_session};

#[test]
fn pause_discards_frames_and_resume_keeps_session_alive_and_stop_is_fast() {
    let pcm_path = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/stt/control_agua.pcm");

    let (event_tx, event_rx) = event_channel();
    let (cmd_tx, cmd_rx) = command_channel();
    spawn_live_session(
        AudioSource::SyntheticPcm {
            path: pcm_path,
            duration_secs: Some(20),
            once: false,
        },
        event_tx,
        cmd_rx,
        || {},
    );

    let mut saw_listening = false;
    let deadline = Instant::now() + Duration::from_secs(10);
    while Instant::now() < deadline {
        if let Ok(UiEvent::StatusChanged(SessionStatus::Listening)) =
            event_rx.recv_timeout(Duration::from_millis(200))
        {
            saw_listening = true;
            break;
        }
    }
    assert!(saw_listening, "la sesión no llegó a Listening");

    cmd_tx.send(AppCommand::TogglePause).unwrap();
    let mut saw_paused = false;
    let deadline = Instant::now() + Duration::from_secs(2);
    while Instant::now() < deadline {
        if let Ok(UiEvent::StatusChanged(SessionStatus::Paused)) =
            event_rx.recv_timeout(Duration::from_millis(100))
        {
            saw_paused = true;
            break;
        }
    }
    assert!(saw_paused, "no cambió a Paused");

    cmd_tx.send(AppCommand::TogglePause).unwrap();
    let mut saw_resumed = false;
    let mut saw_heard = false;
    let deadline = Instant::now() + Duration::from_secs(8);
    while Instant::now() < deadline {
        match event_rx.recv_timeout(Duration::from_millis(200)) {
            Ok(UiEvent::StatusChanged(SessionStatus::Listening)) => saw_resumed = true,
            Ok(UiEvent::HeardUpdated { text }) if !text.is_empty() => {
                saw_heard = true;
                if saw_resumed {
                    break;
                }
            }
            _ => {}
        }
    }
    assert!(saw_resumed, "no reanudó a Listening");
    assert!(saw_heard, "no recibió transcripción tras reanudar");

    let stop_start = Instant::now();
    cmd_tx.send(AppCommand::Stop).unwrap();
    let mut saw_stopped = false;
    while Instant::now() < stop_start + Duration::from_secs(2) {
        if let Ok(UiEvent::StatusChanged(SessionStatus::Stopped)) =
            event_rx.recv_timeout(Duration::from_millis(50))
        {
            saw_stopped = true;
            break;
        }
    }
    assert!(saw_stopped, "no cambió a Stopped");
    assert!(
        stop_start.elapsed() < Duration::from_millis(500),
        "Detener tardó demasiado: {:?}",
        stop_start.elapsed()
    );
}

#[test]
fn stop_then_start_then_stop_restarts_session_and_preserves_history() {
    use crate::domain::turn::{ResolverState, Turn};
    let pcm_path = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/stt/control_agua.pcm");
    let mut state = ResolverState::new(Turn::empty(0), SessionStatus::Listening);
    assert!(state.apply_event(UiEvent::TurnStarted {
        turn_id: 1,
        question: "¿Primera pregunta?".into(),
        heard: "primera".into(),
    }));
    assert!(state.apply_event(UiEvent::TurnCompleted { turn_id: 1 }));

    let run_cycle = |state: &mut ResolverState| {
        let (event_tx, event_rx) = event_channel();
        let (cmd_tx, cmd_rx) = command_channel();
        spawn_live_session(
            AudioSource::SyntheticPcm {
                path: pcm_path.clone(),
                duration_secs: Some(15),
                once: false,
            },
            event_tx,
            cmd_rx,
            || {},
        );
        let mut saw_listening = false;
        let mut saw_heard = false;
        let deadline = Instant::now() + Duration::from_secs(10);
        while Instant::now() < deadline {
            if let Ok(ev) = event_rx.recv_timeout(Duration::from_millis(200)) {
                if matches!(ev, UiEvent::StatusChanged(SessionStatus::Listening)) {
                    saw_listening = true;
                }
                if matches!(&ev, UiEvent::HeardUpdated { text } if !text.is_empty()) {
                    saw_heard = true;
                }
                state.apply_event(ev);
                if saw_listening && saw_heard {
                    break;
                }
            }
        }
        assert!(saw_listening, "la sesión no llegó a Listening");
        assert!(saw_heard, "la sesión no transcribió PCM sintético");
        cmd_tx.send(AppCommand::Stop).unwrap();
        state.stop();
        let stop_deadline = Instant::now() + Duration::from_secs(2);
        let mut saw_stopped = false;
        while Instant::now() < stop_deadline {
            if let Ok(UiEvent::StatusChanged(SessionStatus::Stopped)) =
                event_rx.recv_timeout(Duration::from_millis(50))
            {
                saw_stopped = true;
                break;
            }
        }
        assert!(saw_stopped, "la sesión no emitió Stopped");
        assert_eq!(state.status, SessionStatus::Stopped);
    };

    run_cycle(&mut state);
    state.start();
    assert_eq!(state.status, SessionStatus::Starting);
    assert_eq!(state.history_position(), (1, 1));
    assert_eq!(state.displayed_turn().question, "¿Primera pregunta?");

    run_cycle(&mut state);
    assert_eq!(state.history_position(), (1, 1));
}
