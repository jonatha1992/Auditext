use diesel::connection::SimpleConnection;
use diesel::prelude::*;

use crate::db;
use crate::db::schema::transcripciones::dsl as t;
use crate::live::session::{LiveCommand, LiveEvent, LiveStatus, test_handle};

use super::LiveScreenState;

const SCHEMA: &str = include_str!("../../../tests/fixtures/python_schema.sql");

#[test]
fn stop_drains_pending_events_and_blocks_restart_until_worker_ends() {
    let root = std::env::temp_dir().join(format!("auditext-live-ui-stop-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&root);
    std::fs::create_dir_all(&root).unwrap();
    let db_path = root.join("auditext.db");
    let mut conn = db::connect(&db_path).unwrap();
    conn.batch_execute(SCHEMA).unwrap();
    drop(conn);

    let mut state = LiveScreenState::new(None, None);
    state.db_path = db_path.clone();
    state.save_txt = false;
    state.output_dir = root.join("out");
    let (event_tx, handle, cmd_rx) = test_handle();
    state.session = Some(handle);
    state.status = LiveStatus::Listening;

    state.stop_and_save();
    assert!(state.is_stopping());
    assert!(state.is_active(), "Iniciar debe seguir bloqueado hasta cerrar la captura");
    match cmd_rx.try_recv() {
        Ok(LiveCommand::Stop) => {}
        other => panic!("se esperaba Stop, llegó {other:?}"),
    }
    assert!(state.session.is_some(), "el handle no se suelta antes de drenar");

    event_tx
        .send(LiveEvent::Partial("hola".into()))
        .expect("enviar partial");
    event_tx
        .send(LiveEvent::Final("mundo".into()))
        .expect("enviar final");
    event_tx
        .send(LiveEvent::StatusChanged(LiveStatus::Stopped))
        .expect("enviar stopped");

    assert!(!state.drain_events());
    assert_eq!(state.buffer.visible_text(), "mundo");
    assert!(state.is_stopping(), "el worker todavía no terminó");
    assert!(state.session.is_some());

    drop(event_tx);
    assert!(state.drain_events());
    assert!(!state.is_stopping());
    assert!(!state.is_active());
    assert!(state.session.is_none());
    assert_eq!(state.buffer.visible_text(), "mundo");
    assert_eq!(state.status, LiveStatus::Stopped);

    let mut conn = db::open_read_only(&db_path).unwrap();
    let count: i64 = t::transcripciones.count().get_result(&mut conn).unwrap();
    let text: String = t::transcripciones
        .select(diesel::dsl::max(t::transcription))
        .first::<Option<String>>(&mut conn)
        .unwrap()
        .unwrap_or_default();
    drop(conn);
    assert_eq!(count, 1);
    assert_eq!(text, "mundo");

    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn stop_without_session_finishes_immediately_without_inflight_handle() {
    let mut state = LiveScreenState::new(None, None);
    state.status = LiveStatus::Idle;
    state.stop_and_save();
    assert!(!state.is_stopping());
    assert_eq!(state.status, LiveStatus::Stopped);
    assert!(state.session.is_none());
}
