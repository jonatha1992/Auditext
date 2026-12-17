//! Pruebas de paginado, búsqueda, detalle y borrado sobre el esquema SQLite de Python.

use std::collections::HashSet;
use std::path::PathBuf;

use rusqlite::{Connection, params};

use super::detail::delete_confirmation_text;
use super::store::{PAGE_SIZE, delete_record, fetch_detail, query_page};

const PYTHON_SCHEMA: &str = include_str!("../../../tests/fixtures/python_schema.sql");

fn temp_db(tag: &str) -> PathBuf {
    let path = std::env::temp_dir().join(format!("resolver-hist-{tag}-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    path
}

fn init_python_db(path: &PathBuf) -> Connection {
    let conn = Connection::open(path).unwrap();
    conn.execute_batch(PYTHON_SCHEMA).unwrap();
    conn
}

#[test]
fn pagination_limits_to_50_per_page_with_exact_count_and_no_duplicates() {
    let path = temp_db("page");
    let conn = init_python_db(&path);
    let total = 125usize;
    for i in 1..=total {
        conn.execute(
            "INSERT INTO transcripciones (file_path, file_name, duration, transcription, summary, language, created_at)
             VALUES (?1, ?2, '01:00', ?3, '', 'es', ?4)",
            params![
                format!("rec:{i:04}"),
                format!("Registro {i:03}"),
                format!("Texto de la transcripción número {i}"),
                format!("2026-12-16 {:02}:{:02}:00", i / 60, i % 60),
            ],
        )
        .unwrap();
    }
    drop(conn);

    let p0 = query_page(&path, "", 0).unwrap();
    let p1 = query_page(&path, "", 1).unwrap();
    let p2 = query_page(&path, "", 2).unwrap();
    assert_eq!(p0.items.len(), PAGE_SIZE);
    assert_eq!(p1.items.len(), PAGE_SIZE);
    assert_eq!(p2.items.len(), 25);
    assert_eq!(p0.total_matching, total);
    assert_eq!(p0.total_all, total);
    assert_eq!(p0.total_pages(), 3);
    assert_eq!(p0.items[0].file_name, "Registro 125");
    assert_eq!(p2.items.last().unwrap().file_name, "Registro 001");

    let ids: HashSet<i64> = p0
        .items
        .iter()
        .chain(&p1.items)
        .chain(&p2.items)
        .map(|item| item.id)
        .collect();
    assert_eq!(ids.len(), total);

    // Página fuera de rango se ajusta a la última válida.
    let clamped = query_page(&path, "", 99).unwrap();
    assert_eq!(clamped.page, 2);
    assert_eq!(clamped.items.len(), 25);

    let _ = std::fs::remove_file(&path);
}

#[test]
fn search_matches_name_transcription_summary_and_escapes_wildcards() {
    let path = temp_db("search");
    let conn = init_python_db(&path);
    conn.execute(
        "INSERT INTO transcripciones (file_path, file_name, duration, transcription, summary, language)
         VALUES ('a', 'Clase Prolog', '10:00', 'Hechos y reglas en Prolog', 'Resumen logico', 'es')",
        [],
    )
    .unwrap();
    conn.execute(
        "INSERT INTO transcripciones (file_path, file_name, duration, transcription, summary, language)
         VALUES ('b', 'Descuento 50% especial', '02:00', 'Oferta literal con porcentaje', '', 'es')",
        [],
    )
    .unwrap();
    conn.execute(
        "INSERT INTO transcripciones (file_path, file_name, duration, transcription, summary, language)
         VALUES ('c', 'Entrevista tecnica', '05:00', 'Arquitectura distribuida', 'Clave: heuristica', 'es')",
        [],
    )
    .unwrap();
    drop(conn);

    let by_name = query_page(&path, "Prolog", 0).unwrap();
    assert_eq!(by_name.total_matching, 1);
    assert_eq!(by_name.total_all, 3);
    assert_eq!(by_name.items[0].file_path, "a");
    assert!(by_name.items[0].has_summary);

    let by_summary = query_page(&path, "heuristica", 0).unwrap();
    assert_eq!(by_summary.total_matching, 1);
    assert_eq!(by_summary.items[0].file_path, "c");

    // El carácter '%' debe buscarse literalmente, no como comodín que matchee todo.
    let literal_pct = query_page(&path, "50%", 0).unwrap();
    assert_eq!(literal_pct.total_matching, 1);
    assert_eq!(literal_pct.items[0].file_path, "b");

    let empty = query_page(&path, "inexistente_xyz", 0).unwrap();
    assert_eq!(empty.total_matching, 0);
    assert!(empty.items.is_empty());

    let _ = std::fs::remove_file(&path);
}

#[test]
fn detail_and_delete_remove_transcription_and_chat_messages_but_keep_audio() {
    let path = temp_db("delete");
    let conn = init_python_db(&path);
    let audio_dir = path.parent().unwrap().join("data").join("audios");
    std::fs::create_dir_all(&audio_dir).unwrap();
    let audio_path = audio_dir.join(format!("audio_delete_test_{}.wav", std::process::id()));
    std::fs::write(&audio_path, b"audio-data").unwrap();
    let audio_path_str = audio_path.to_string_lossy().into_owned();
    conn.execute(
        "INSERT INTO transcripciones (file_path, file_name, duration, transcription, summary, language)
         VALUES (?1, 'Audiencia 1', '03:15', '[00:00 - 00:05] Buen dia', 'Resumen breve', 'es')",
        [&audio_path_str],
    )
    .unwrap();
    let id = conn.last_insert_rowid();
    conn.execute(
        "INSERT INTO chat_messages (file_path, role, content) VALUES (?1, 'user', 'hola')",
        [&audio_path_str],
    )
    .unwrap();
    drop(conn);

    let detail = fetch_detail(&path, id).unwrap().unwrap();
    assert_eq!(detail.file_name, "Audiencia 1");
    assert_eq!(detail.transcription, "[00:00 - 00:05] Buen dia");
    assert_eq!(detail.summary, "Resumen breve");

    assert!(delete_record(&path, id, &audio_path_str).unwrap());
    assert!(fetch_detail(&path, id).unwrap().is_none());
    assert!(audio_path.is_file(), "el audio no debe borrarse al eliminar el registro");

    let conn = Connection::open(&path).unwrap();
    let remaining_chat: i64 = conn
        .query_row(
            "SELECT COUNT(*) FROM chat_messages WHERE file_path = ?1",
            [&audio_path_str],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(remaining_chat, 0);
    drop(conn);
    let _ = std::fs::remove_file(&path);
    let _ = std::fs::remove_file(&audio_path);
}

#[test]
fn delete_record_propagates_chat_messages_delete_error() {
    let path = temp_db("delete-chat-error");
    let conn = init_python_db(&path);
    conn.execute(
        "INSERT INTO transcripciones (file_path, file_name, duration, transcription, summary, language)
         VALUES ('audio_err.wav', 'Audiencia error', '01:00', 'texto', '', 'es')",
        [],
    )
    .unwrap();
    let id = conn.last_insert_rowid();
    conn.execute(
        "INSERT INTO chat_messages (file_path, role, content) VALUES ('audio_err.wav', 'user', 'hola')",
        [],
    )
    .unwrap();
    conn.execute_batch(
        "CREATE TRIGGER fail_chat_delete BEFORE DELETE ON chat_messages
         BEGIN SELECT RAISE(ABORT, 'chat delete bloqueado'); END;",
    )
    .unwrap();
    drop(conn);

    let err = delete_record(&path, id, "audio_err.wav").unwrap_err();
    assert!(err.contains("mensajes del chat"), "error inesperado: {err}");
    let _ = std::fs::remove_file(&path);
}

#[test]
fn delete_confirmation_matches_python_and_preserves_audio_wording() {
    let text = delete_confirmation_text("Clase 1");
    assert!(text.contains("¿Estás seguro de que querés borrar la transcripción de 'Clase 1' del historial?"));
    assert!(text.contains("Esta acción no eliminará tu archivo de audio, solo el registro guardado."));
}

#[test]
fn missing_database_returns_empty_page_without_creating_file() {
    let path = temp_db("missing");
    let page = query_page(&path, "algo", 0).unwrap();
    assert_eq!(page.total_all, 0);
    assert!(page.items.is_empty());
    assert!(!path.exists());
}
