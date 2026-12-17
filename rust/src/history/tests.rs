//! Pruebas de persistencia y carga del historial en SQLite.

use super::*;
use crate::domain::events::UiEvent;
use crate::domain::turn::{ResolverState, SessionStatus};

#[test]
fn writer_flushes_to_python_history_and_loads_only_the_latest_turns() {
    let path = std::env::temp_dir().join(format!("resolver-history-{}.db", std::process::id()));
    let conn = Connection::open(&path).unwrap();
    conn.execute_batch(SCHEMA).unwrap();
    conn.execute(
        "INSERT INTO transcripciones (file_path, file_name, transcription) VALUES (?1, ?2, ?3)",
        ["entrevista.txt", "Entrevista", "registro de Python"],
    )
    .unwrap();
    assert!(load(&path).unwrap().is_empty());

    let (error_tx, error_rx) = unbounded();
    let writer =
        HistoryWriter::spawn(path.clone(), move |error| error_tx.send(error).unwrap()).unwrap();
    let turn = Turn {
        turn_id: 1,
        question: "¿Qué es?".into(),
        answer: "Respuesta **breve**\n\nPREGUNTA\n  Cita\n".into(),
        ideas: vec!["Uno\ncon ejemplo".into(), "Dos".into()],
        details: "Detalle".into(),
        heard: "que es".into(),
    };
    for i in 0..HISTORY_LIMIT + 3 {
        assert!(writer.enqueue(&Turn {
            question: format!("{} {i}", turn.question),
            ..turn.clone()
        }));
    }
    drop(writer);
    assert!(error_rx.try_iter().next().is_none());

    let count: usize = conn
        .query_row("SELECT COUNT(*) FROM transcripciones", [], |row| row.get(0))
        .unwrap();
    assert_eq!(count, HISTORY_LIMIT + 4);
    let plan: String = conn
        .query_row(
            &format!("EXPLAIN QUERY PLAN {RECENT}"),
            [HISTORY_LIMIT],
            |row| row.get(3),
        )
        .unwrap();
    assert!(
        plan.contains("USING INDEX sqlite_autoindex_transcripciones_1"),
        "{plan}"
    );
    let archived = load(&path).unwrap();
    assert_eq!(archived.len(), HISTORY_LIMIT);
    assert_eq!(archived[0].question, "¿Qué es? 3");
    let mut state = ResolverState::new(Turn::empty(0), SessionStatus::Starting);
    state.preload_history(archived);
    assert_eq!(state.history_position(), (20, 20));
    assert_eq!(
        state.displayed_turn(),
        &Turn {
            turn_id: u64::MAX - 24,
            question: "¿Qué es? 22".into(),
            ..turn
        }
    );
    assert_eq!(state.displayed_heard(), "que es");
    assert!(state.apply_event(UiEvent::TurnStarted {
        turn_id: 1,
        question: "Turno en vivo".into(),
        heard: "escuchado en vivo".into()
    }));
    assert_eq!(state.history_position(), (20, 20));
    assert_eq!(state.displayed_turn().question, "Turno en vivo");
    state.show_history_position(1);
    assert_eq!(state.displayed_turn().question, "¿Qué es? 4");
    drop(conn);
    std::fs::remove_file(path).unwrap();
}

#[test]
fn preload_does_not_create_a_missing_database() {
    let path = std::env::temp_dir().join(format!("resolver-no-create-{}.db", std::process::id()));
    assert!(load(&path).unwrap().is_empty());
    assert!(!path.exists());
}

#[test]
fn database_path_prefers_override_then_selected_data_home() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"));
    assert_eq!(
        database_path_with(Some(root), Some(std::ffi::OsStr::new("X:/tmp.db"))),
        PathBuf::from("X:/tmp.db")
    );
    assert_eq!(database_path_with(Some(root), None), root.join("auditext.db"));
}

#[test]
fn python_schema_fixture_matches_history_columns_and_roundtrips() {
    let schema_sql = include_str!("../../tests/fixtures/python_schema.sql");
    let path = std::env::temp_dir().join(format!("resolver-py-schema-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let conn = Connection::open(&path).unwrap();
    conn.execute_batch(schema_sql).unwrap();

    let mut stmt = conn.prepare("PRAGMA table_info(transcripciones)").unwrap();
    let cols: std::collections::HashMap<String, String> = stmt
        .query_map([], |row| {
            Ok((row.get::<_, String>(1)?, row.get::<_, String>(2)?.to_ascii_uppercase()))
        })
        .unwrap()
        .map(Result::unwrap)
        .collect();
    drop(stmt);

    for (name, expected_type) in [
        ("id", "INTEGER"),
        ("file_path", "TEXT"),
        ("file_name", "TEXT"),
        ("duration", "TEXT"),
        ("transcription", "TEXT"),
        ("summary", "TEXT"),
        ("language", "TEXT"),
        ("created_at", "TIMESTAMP"),
    ] {
        assert_eq!(
            cols.get(name).map(String::as_str),
            Some(expected_type),
            "columna {name} ausente o tipo incompatible en python_schema.sql"
        );
    }

    let mut idx_stmt = conn.prepare("PRAGMA index_list(transcripciones)").unwrap();
    let has_unique_index = idx_stmt
        .query_map([], |row| Ok(row.get::<_, i64>(2)? != 0))
        .unwrap()
        .any(Result::unwrap);
    drop(idx_stmt);
    assert!(has_unique_index, "falta índice UNIQUE en transcripciones.file_path");
    drop(conn);

    let (error_tx, error_rx) = unbounded();
    let writer = HistoryWriter::spawn(path.clone(), move |e| error_tx.send(e).unwrap()).unwrap();
    let turn = Turn {
        turn_id: 1,
        question: "¿Qué valida este test?".into(),
        answer: "Compatibilidad de esquema Python-Rust".into(),
        ideas: vec!["Mismas columnas".into()],
        details: "Sin migración de datos".into(),
        heard: "que valida este test".into(),
    };
    assert!(writer.enqueue(&turn));
    drop(writer);
    assert!(error_rx.try_iter().next().is_none());

    let loaded = load(&path).unwrap();
    assert_eq!(loaded.len(), 1);
    assert_eq!(loaded[0].question, turn.question);
    assert_eq!(loaded[0].answer, turn.answer);
    assert_eq!(loaded[0].ideas, turn.ideas);
    assert_eq!(loaded[0].details, turn.details);
    assert_eq!(loaded[0].heard, turn.heard);
    std::fs::remove_file(path).unwrap();
}

#[test]
fn save_resolver_session_writes_db_row_and_txt_file() {
    let base = std::env::temp_dir().join(format!("resolver-save-session-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&base);
    std::fs::create_dir_all(&base).unwrap();
    let db = base.join("test.db");
    let t1 = Turn {
        turn_id: 1,
        question: "¿Qué es A*?".into(),
        answer: "Algoritmo de búsqueda informada.".into(),
        ideas: vec!["Usa f = g + h".into(), "Heurística admisible".into()],
        details: "Combina costo real y estimado.".into(),
        heard: "que es a estrella".into(),
    };
    let saved = save_resolver_session(&db, &base, Some("Inteligencia Artificial"), &[&t1]).unwrap();
    assert_eq!(saved.file_name, "Resolución Inteligencia Artificial");
    let txt = saved.txt_path.expect("debe crear TXT");
    let body = std::fs::read_to_string(&txt).unwrap();
    assert!(body.contains("PREGUNTA 1"));
    assert!(body.contains("¿Qué es A*?"));
    assert!(body.contains("IDEAS CLAVE"));
    assert!(body.contains("- Usa f = g + h"));
    let conn = Connection::open(&db).unwrap();
    let (row_name, row_path): (String, String) = conn
        .query_row(
            "SELECT file_name, file_path FROM transcripciones WHERE file_path = ?1",
            [&saved.db_file_path],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .unwrap();
    assert_eq!(row_name, "Resolución Inteligencia Artificial");
    assert_eq!(row_path, txt.to_string_lossy());
    assert!(load(&db).unwrap().is_empty());
    drop(conn);
    std::fs::remove_dir_all(&base).unwrap();
}
