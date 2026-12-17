//! Persistencia de transcripciones de archivos en la tabla compartida `transcripciones`.

use std::fs;
use std::path::Path;
use std::time::Duration;

use rusqlite::{Connection, params};

use super::{FileTranscriptionResult, format_time};

const SCHEMA: &str = "CREATE TABLE IF NOT EXISTS transcripciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT UNIQUE,
    file_name TEXT,
    duration TEXT,
    transcription TEXT,
    summary TEXT,
    language TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)";

pub fn save_file_transcription(
    db_path: &Path,
    result: &FileTranscriptionResult,
) -> Result<(), String> {
    let text = result.formatted_text.trim();
    if text.is_empty() {
        return Err("No se generó texto transcripto para guardar.".to_owned());
    }
    if let Some(parent) = db_path.parent()
        && !parent.as_os_str().is_empty()
    {
        fs::create_dir_all(parent)
            .map_err(|err| format!("No se pudo crear carpeta de base de datos: {err}"))?;
    }
    let conn = Connection::open(db_path)
        .map_err(|err| format!("No se pudo abrir la base de datos: {err}"))?;
    conn.busy_timeout(Duration::from_secs(2))
        .map_err(|err| format!("Error configurando SQLite: {err}"))?;
    conn.execute_batch(SCHEMA)
        .map_err(|err| format!("Error asegurando tabla transcripciones: {err}"))?;

    let file_path = result.path.to_string_lossy().into_owned();
    let duration = format_time(result.duration_secs);
    conn.execute(
        "INSERT OR REPLACE INTO transcripciones
         (file_path, file_name, duration, transcription, summary, language)
         VALUES (?1, ?2, ?3, ?4, '', ?5)",
        params![file_path, result.file_name, duration, text, result.language],
    )
    .map_err(|err| format!("No se pudo guardar la transcripción en historial: {err}"))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    #[test]
    fn saves_row_compatible_with_python_schema() {
        let root = std::env::temp_dir().join(format!("auditext-files-store-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&root).unwrap();
        let db = root.join("auditext.db");

        let schema = include_str!("../../tests/fixtures/python_schema.sql");
        let conn = Connection::open(&db).unwrap();
        conn.execute_batch(schema).unwrap();
        drop(conn);

        let res = FileTranscriptionResult {
            path: PathBuf::from("E:/audios/demo.mp3"),
            file_name: "demo.mp3".into(),
            duration_secs: 75.4,
            decode_secs: 0.01,
            transcribe_secs: 1.2,
            speech_secs: 70.0,
            language: "es".into(),
            segments: Vec::new(),
            formatted_text: "[00:00 - 00:05] Hola prueba".into(),
            plain_text: "Hola prueba".into(),
        };
        save_file_transcription(&db, &res).unwrap();

        let conn = Connection::open(&db).unwrap();
        let (name, dur, txt, lang): (String, String, String, String) = conn
            .query_row(
                "SELECT file_name, duration, transcription, language FROM transcripciones WHERE file_path = ?1",
                ["E:/audios/demo.mp3"],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
            )
            .unwrap();
        assert_eq!(name, "demo.mp3");
        assert_eq!(dur, "01:15");
        assert_eq!(txt, "[00:00 - 00:05] Hola prueba");
        assert_eq!(lang, "es");
        drop(conn);
        let _ = fs::remove_dir_all(&root);
    }
}
