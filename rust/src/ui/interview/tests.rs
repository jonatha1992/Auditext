use crate::interview::session::Transcript;

use super::InterviewScreen;

#[test]
fn discard_unsaved_unblocks_new_session_and_clears_notice() {
    let mut screen = InterviewScreen::default();
    let transcript = Transcript::new("Entrevista", "Prueba").unwrap();
    screen.unsaved = Some(transcript);
    screen.notice = Some("No se pudo guardar la sesión.".into());

    assert!(!screen.can_start_new_session());
    screen.discard_unsaved();

    assert!(screen.unsaved.is_none());
    assert!(screen.notice.is_none());
    assert!(screen.can_start_new_session());
    assert!(screen.coach.active_turn.question.is_empty());
}

#[test]
fn can_start_new_session_is_blocked_while_saving_or_unsaved() {
    let mut screen = InterviewScreen::default();
    assert!(screen.can_start_new_session());
    screen.unsaved = Some(Transcript::new("Simulacro", "").unwrap());
    assert!(!screen.can_start_new_session());
    screen.unsaved = None;
    assert!(screen.can_start_new_session());
}
