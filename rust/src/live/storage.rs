//! Persistencia de sesiones En vivo en `transcripciones` (SQLite) y TXT opcional.

use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use diesel::prelude::*;
use diesel::result::QueryResult;

use crate::db;
use crate::db::models::NuevaTranscripcion;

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
    let mut conn = db::open(db_path)
        .map_err(|err| format!("No se pudo abrir la base de datos: {err}"))?;

    let db_file_path = if let Some(path) = &txt_path {
        let path_str = path.to_string_lossy().into_owned();
        let record = NuevaTranscripcion {
            file_path: &path_str,
            file_name: &safe_name,
            duration: &duration,
            transcription: text,
            summary: "",
            language,
        };
        use crate::db::schema::transcripciones::dsl as t;
        diesel::insert_into(t::transcripciones)
            .values(&record)
            .execute(&mut conn)
            .map_err(|err| format!("No se pudo guardar en historial: {err}"))?;
        path_str
    } else {
        let file_path = conn
            .immediate_transaction(|conn| -> QueryResult<String> {
                use crate::db::schema::sqlite_sequence::dsl as seq;
                let current = seq::sqlite_sequence
                    .filter(seq::name.eq("transcripciones"))
                    .select(seq::seq)
                    .first::<Option<i64>>(conn)
                    .optional()?
                    .flatten()
                    .unwrap_or(0);
                let file_path = format!("{prefix}{:020}", current + 1);
                let record = NuevaTranscripcion {
                    file_path: &file_path,
                    file_name: &safe_name,
                    duration: &duration,
                    transcription: text,
                    summary: "",
                    language,
                };
                use crate::db::schema::transcripciones::dsl as t;
                diesel::insert_into(t::transcripciones)
                    .values(&record)
                    .execute(conn)?;
                Ok(file_path)
            })
            .map_err(|err| format!("No se pudo guardar en historial: {err}"))?;
        use crate::db::schema::transcripciones::dsl as t;
        t::transcripciones
            .filter(t::file_path.eq(file_path.as_str()))
            .select(t::file_path.assume_not_null())
            .first::<String>(&mut conn)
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
    use diesel::connection::SimpleConnection;

    use crate::db::schema::transcripciones::dsl as t;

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
        let mut conn = db::connect(&db_path).unwrap();
        conn.batch_execute(schema_sql).unwrap();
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

        let mut conn = db::open_read_only(&db_path).unwrap();
        let count: i64 = t::transcripciones.count().get_result(&mut conn).unwrap();
        assert_eq!(count, 3);
        let (duration, lang, text): (String, String, String) = t::transcripciones
            .filter(t::id.eq(1i64))
            .select((
                t::duration.assume_not_null(),
                t::language.assume_not_null(),
                t::transcription.assume_not_null(),
            ))
            .first(&mut conn)
            .unwrap();
        assert_eq!(duration, "01:15");
        assert_eq!(lang, "es");
        assert_eq!(text, "Texto transcripto en vivo");
        drop(conn);

        assert!(crate::history::load(&db_path).unwrap().is_empty());
        let _ = fs::remove_dir_all(&root);
    }
}
