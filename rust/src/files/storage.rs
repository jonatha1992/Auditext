//! Persistencia de transcripciones de archivos en la tabla compartida `transcripciones`.

use std::fs;
use std::path::Path;

use diesel::prelude::*;

use crate::db;
use crate::db::models::NuevaTranscripcion;

use super::{FileTranscriptionResult, format_time};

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
    let mut conn = db::open(db_path)
        .map_err(|err| format!("No se pudo abrir la base de datos: {err}"))?;

    let file_path = result.path.to_string_lossy();
    let duration = format_time(result.duration_secs);
    let record = NuevaTranscripcion {
        file_path: &file_path,
        file_name: &result.file_name,
        duration: &duration,
        transcription: text,
        summary: "",
        language: &result.language,
    };
    use crate::db::schema::transcripciones::dsl as t;
    diesel::replace_into(t::transcripciones)
        .values(&record)
        .execute(&mut conn)
        .map_err(|err| format!("No se pudo guardar la transcripción en historial: {err}"))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    use diesel::connection::SimpleConnection;

    use crate::db::schema::transcripciones::dsl as t;

    #[test]
    fn saves_row_compatible_with_python_schema() {
        let root = std::env::temp_dir().join(format!("auditext-files-store-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&root).unwrap();
        let db = root.join("auditext.db");

        let schema = include_str!("../../tests/fixtures/python_schema.sql");
        let mut conn = db::connect(&db).unwrap();
        conn.batch_execute(schema).unwrap();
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

        let mut conn = db::open_read_only(&db).unwrap();
        let (name, dur, txt, lang): (String, String, String, String) = t::transcripciones
            .filter(t::file_path.eq("E:/audios/demo.mp3"))
            .select((
                t::file_name.assume_not_null(),
                t::duration.assume_not_null(),
                t::transcription.assume_not_null(),
                t::language.assume_not_null(),
            ))
            .first(&mut conn)
            .unwrap();
        assert_eq!(name, "demo.mp3");
        assert_eq!(dur, "01:15");
        assert_eq!(txt, "[00:00 - 00:05] Hola prueba");
        assert_eq!(lang, "es");
        drop(conn);
        let _ = fs::remove_dir_all(&root);
    }
}
