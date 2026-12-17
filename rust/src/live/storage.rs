//! Persistencia de sesiones En vivo en `transcripciones` (SQLite) y TXT opcional.

use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use rusqlite::{Connection, params};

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

#[derive(Debug, Clone)]
pub struct LiveSessionRecord {
    pub file_name: String,
    pub duration_secs: u64,
    pub transcription: String,
    pub language: String,
    pub save_txt: bool,
    pub output_dir: PathBuf,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SavedLiveSession {
    pub db_file_path: String,
    pub file_name: String,
    pub txt_path: Option<PathBuf>,
}

pub fn default_output_dir() -> PathBuf {
    if let Some(custom) = std::env::var_os("AUDITEXT_LIVE_DIR")
        && !custom.is_empty()
    {
        return PathBuf::from(custom);
    }
    let home = std::env::var_os("USERPROFILE")
        .or_else(|| std::env::var_os("HOME"))
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    home.join("Documents").join("LiveTranscribe")
}

pub fn format_duration(secs: u64) -> String {
    let hours = secs / 3600;
    let mins = (secs % 3600) / 60;
    let rem = secs % 60;
    if hours > 0 {
        format!("{hours:02}:{mins:02}:{rem:02}")
    } else {
        format!("{mins:02}:{rem:02}")
    }
}

pub fn default_session_name() -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    format!("En vivo {secs}")
}

pub fn sanitize_name(raw: &str) -> String {
    let cleaned: String = raw
        .trim()
        .chars()
        .map(|ch| match ch {
            '\\' | '/' | '*' | '?' | '"' | '<' | '>' | '|' | ':' => '_',
            _ => ch,
        })
        .collect();
    if cleaned.is_empty() {
        default_session_name()
    } else {
        cleaned
    }
}

pub fn save_session(db_path: &Path, record: &LiveSessionRecord) -> Result<SavedLiveSession, String> {
    save_transcript(db_path, record, "envivo-rust:")
}

pub(crate) fn save_transcript(db_path: &Path, record: &LiveSessionRecord, prefix: &str) -> Result<SavedLiveSession, String> {
    let text = record.transcription.trim();
    if text.is_empty() {
        return Err("No hay texto transcripto para guardar.".into());
    }
    let safe_name = sanitize_name(&record.file_name);
    let duration = format_duration(record.duration_secs);
    let language = if record.language.trim().is_empty() {
        "es"
    } else {
        record.language.trim()
    };

    let txt_path = if record.save_txt {
        let path = write_unique_txt(&record.output_dir, &safe_name, text)?;
        Some(path)
    } else {
        None
    };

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
        .map_err(|err| format!("Error asegurando esquema de historial: {err}"))?;

    let db_file_path = if let Some(path) = &txt_path {
        let path_str = path.to_string_lossy().into_owned();
        conn.execute(
            "INSERT INTO transcripciones (file_path, file_name, duration, transcription, summary, language)
             VALUES (?1, ?2, ?3, ?4, '', ?5)",
            params![path_str, safe_name, duration, text, language],
        )
        .map_err(|err| format!("No se pudo guardar en historial: {err}"))?;
        path_str
    } else {
        conn.execute(
            "INSERT INTO transcripciones (file_path, file_name, duration, transcription, summary, language)
             VALUES (?5 || printf('%020d', 1 + COALESCE(
                         (SELECT seq FROM sqlite_sequence WHERE name='transcripciones'), 0)),
                     ?1, ?2, ?3, '', ?4)",
            params![safe_name, duration, text, language, prefix],
        )
        .map_err(|err| format!("No se pudo guardar en historial: {err}"))?;
        let row_id = conn.last_insert_rowid();
        conn.query_row(
            "SELECT file_path FROM transcripciones WHERE id = ?1",
            [row_id],
            |row| row.get::<_, String>(0),
        )
        .map_err(|err| format!("No se pudo confirmar el registro guardado: {err}"))?
    };

    Ok(SavedLiveSession {
        db_file_path,
        file_name: safe_name,
        txt_path,
    })
}

fn write_unique_txt(dir: &Path, base_name: &str, text: &str) -> Result<PathBuf, String> {
    fs::create_dir_all(dir)
        .map_err(|err| format!("No se pudo crear carpeta de grabaciones: {err}"))?;
    let mut candidate = dir.join(format!("{base_name}.txt"));
    let mut suffix = 2u32;
    while candidate.exists() {
        candidate = dir.join(format!("{base_name}-{suffix}.txt"));
        suffix += 1;
    }
    fs::write(&candidate, format!("{text}\n"))
        .map_err(|err| format!("No se pudo guardar el archivo TXT: {err}"))?;
    Ok(candidate)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn format_duration_handles_minutes_and_hours() {
        assert_eq!(format_duration(0), "00:00");
        assert_eq!(format_duration(65), "01:05");
        assert_eq!(format_duration(3661), "01:01:01");
    }

    #[test]
    fn saves_to_python_schema_with_optional_txt_and_isolates_from_resolver_history() {
        let root = std::env::temp_dir().join(format!("auditext-live-store-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&root).unwrap();
        let db_path = root.join("auditext.db");
        let out_dir = root.join("out");

        let schema_sql = include_str!("../../tests/fixtures/python_schema.sql");
        let conn = Connection::open(&db_path).unwrap();
        conn.execute_batch(schema_sql).unwrap();
        drop(conn);

        let rec_txt = LiveSessionRecord {
            file_name: "Reunión: prueba/1".into(),
            duration_secs: 75,
            transcription: "Texto transcripto en vivo".into(),
            language: "es".into(),
            save_txt: true,
            output_dir: out_dir.clone(),
        };
        let first = save_session(&db_path, &rec_txt).unwrap();
        let second = save_session(&db_path, &rec_txt).unwrap();
        assert!(first.txt_path.as_ref().unwrap().is_file());
        assert!(second.txt_path.as_ref().unwrap().is_file());
        assert_ne!(first.txt_path, second.txt_path);
        assert_eq!(first.file_name, "Reunión_ prueba_1");

        let rec_db_only = LiveSessionRecord {
            save_txt: false,
            ..rec_txt
        };
        let third = save_session(&db_path, &rec_db_only).unwrap();
        assert!(third.txt_path.is_none());
        assert!(third.db_file_path.starts_with("envivo-rust:"));

        let conn = Connection::open(&db_path).unwrap();
        let count: usize = conn
            .query_row("SELECT COUNT(*) FROM transcripciones", [], |row| row.get(0))
            .unwrap();
        assert_eq!(count, 3);
        let (duration, lang, text): (String, String, String) = conn
            .query_row(
                "SELECT duration, language, transcription FROM transcripciones WHERE id = 1",
                [],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
            )
            .unwrap();
        assert_eq!(duration, "01:15");
        assert_eq!(lang, "es");
        assert_eq!(text, "Texto transcripto en vivo");
        drop(conn);

        assert!(crate::history::load(&db_path).unwrap().is_empty());
        let _ = fs::remove_dir_all(&root);
    }
}
