use std::time::Instant;

use super::levels::StatusTone;
use super::{MicPhase, MicTestScreenState, TEST_TIMEOUT};

#[test]
fn watchdog_times_out_stuck_test_and_restores_idle_screen() {
    let mut state = MicTestScreenState::new(None);
    state.phase = MicPhase::Recording;
    state.token = 7;
    state.transcription_text = "Grabando audio de prueba...".into();
    state.test_deadline = Some(Instant::now() + TEST_TIMEOUT);
    let deadline = state.test_deadline.unwrap();

    assert!(!state.check_watchdog(deadline - std::time::Duration::from_secs(1)));
    assert!(state.check_watchdog(deadline));

    assert_eq!(state.phase, MicPhase::Idle);
    assert!(!state.is_busy());
    assert_eq!(state.token, 8);
    assert!(state.test_deadline.is_none());
    assert_eq!(state.status_tone, StatusTone::Danger);
    assert!(state.status_text.contains("no respondió en 90 segundos"));
}

#[test]
fn watchdog_does_not_fire_for_monitor_or_finished_test() {
    let mut state = MicTestScreenState::new(None);
    state.phase = MicPhase::Monitoring;
    state.test_deadline = None;
    assert!(!state.check_watchdog(Instant::now() + TEST_TIMEOUT));
    assert_eq!(state.phase, MicPhase::Monitoring);
}
