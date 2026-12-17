//! Persistencia asíncrona en SQLite del historial de turnos de Resolver.

use std::io;
use std::path::{Path, PathBuf};
use std::thread::{self, JoinHandle};
use std::time::Duration;

use crossbeam_channel::{Sender, unbounded};
use rusqlite::{Connection, OpenFlags, params};

use crate::domain::turn::{HISTORY_LIMIT, Turn};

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

const RECENT: &str = "SELECT id, transcription FROM transcripciones
    WHERE file_path GLOB 'resolver-rust:*'
    ORDER BY file_path DESC LIMIT ?1";

pub fn database_path() -> PathBuf {
    database_path_with(crate::paths::data_home().ok(), std::env::var_os("AUDITEXT_DB").as_deref())
}

fn database_path_with(home: Option<&Path>, explicit: Option<&std::ffi::OsStr>) -> PathBuf {
    if let Some(path) = explicit.filter(|path| !path.is_empty()) {
        return PathBuf::from(path);
    }
    home.unwrap_or_else(|| Path::new("")).join("auditext.db")
}

pub fn load(path: &Path) -> Result<Vec<Turn>, Box<dyn std::error::Error>> {
    if !path.try_exists()? {
        return Ok(Vec::new());
    }
    let conn = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    conn.busy_timeout(Duration::from_millis(100))?;
    let exists = conn.query_row(
        "SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name='transcripciones')",
        [],
        |row| row.get::<_, bool>(0),
    )?;
    if !exists {
        return Ok(Vec::new());
    }
    let mut statement = conn.prepare(RECENT)?;
    let mut turns = statement
        .query_map([HISTORY_LIMIT], |row| {
            // Archived IDs must not be mistaken for the live session's counters.
            Ok(parse_transcript(
                u64::MAX - row.get::<_, u64>(0)?,
                &row.get::<_, String>(1)?,
            ))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    turns.reverse();
    Ok(turns)
}

fn save(conn: &Connection, turn: &Turn) -> rusqlite::Result<()> {
    // A text-only record has no audio path. The sortable key reuses Python's
    // UNIQUE index and is allocated inside the insert, including across processes.
    conn.execute(
        "INSERT INTO transcripciones (file_path, file_name, duration, transcription, summary, language)
         VALUES ('resolver-rust:' || printf('%020d', 1 + COALESCE(
                     (SELECT seq FROM sqlite_sequence WHERE name='transcripciones'), 0)),
                 ?1, '00:00', ?2, '', 'es')",
        params![format!("Resolución: {}", turn.question), transcript(turn)],
    )?;
    Ok(())
}

fn transcript(turn: &Turn) -> String {
    let mut sections = Vec::new();
    for (label, text) in [
        ("PREGUNTA", &turn.question),
        ("RESPUESTA CORTA", &turn.answer),
    ]
    .into_iter()
    .chain(turn.ideas.iter().map(|idea| ("IDEA CLAVE", idea)))
    .chain([
        ("RESPUESTA AMPLIADA", &turn.details),
        ("TRANSCRIPCIÓN ESCUCHADA", &turn.heard),
    ]) {
        let body = text.replace('\n', "\n  ");
        sections.push(format!("{label}\n  {body}"));
    }
    sections.join("\n\n")
}

fn parse_transcript(turn_id: u64, text: &str) -> Turn {
    let mut turn = Turn::empty(turn_id);
    for section in text.split("\n\n") {
        if let Some((label, body)) = section.split_once("\n  ") {
            let body = body.replace("\n  ", "\n");
            match label {
                "PREGUNTA" => turn.question = body,
                "RESPUESTA CORTA" => turn.answer = body,
                "IDEA CLAVE" => turn.ideas.push(body),
                "RESPUESTA AMPLIADA" => turn.details = body,
                "TRANSCRIPCIÓN ESCUCHADA" => turn.heard = body,
                _ => {}
            }
        }
    }
    turn
}

pub struct HistoryWriter(Option<(Sender<Turn>, JoinHandle<()>)>);

impl HistoryWriter {
    pub fn spawn(
        path: PathBuf,
        report_error: impl Fn(String) + Send + 'static,
    ) -> io::Result<Self> {
        let (tx, rx) = unbounded();
        let worker = thread::Builder::new()
            .name("resolver-history".into())
            .spawn(move || {
                let mut conn = None;
                for turn in rx {
                    let result = (|| {
                        if conn.is_none() {
                            let opened = Connection::open(&path)?;
                            opened.busy_timeout(Duration::from_secs(2))?;
                            opened.execute_batch(SCHEMA)?;
                            conn = Some(opened);
                        }
                        save(conn.as_ref().expect("conexión inicializada"), &turn)
                    })();
                    if let Err(err) = result {
                        eprintln!("[historial] Error guardando en {}: {err}", path.display());
                        report_error("No se pudo guardar el turno en el historial.".into());
                    }
                }
            })?;
        Ok(Self(Some((tx, worker))))
    }

    pub fn enqueue(&self, turn: &Turn) -> bool {
        let (tx, _) = self.0.as_ref().expect("hilo de historial activo");
        tx.send(turn.clone()).is_ok()
    }
}

impl Drop for HistoryWriter {
    fn drop(&mut self) {
        let (tx, worker) = self.0.take().expect("hilo de historial activo");
        drop(tx);
        if worker.join().is_err() {
            eprintln!("[historial] El hilo de guardado terminó de forma inesperada.");
        }
    }
}

pub fn format_session_transcript(turns: &[&Turn]) -> String {
    let mut blocks = Vec::new();
    for (idx, turn) in turns.iter().enumerate() {
        if turn.question.trim().is_empty() && turn.answer.trim().is_empty() {
            continue;
        }
        let mut parts = vec![format!("PREGUNTA {}\n{}", idx + 1, turn.question.trim())];
        if !turn.answer.trim().is_empty() {
            parts.push(format!("RESPUESTA CORTA\n{}", turn.answer.trim()));
        }
        if !turn.ideas.is_empty() {
            parts.push(format!("IDEAS CLAVE\n- {}", turn.ideas.join("\n- ")));
        }
        if !turn.details.trim().is_empty() {
            parts.push(format!("RESPUESTA AMPLIADA\n{}", turn.details.trim()));
        }
        if !turn.heard.trim().is_empty() {
            parts.push(format!("TRANSCRIPCIÓN ESCUCHADA\n{}", turn.heard.trim()));
        }
        blocks.push(parts.join("\n\n"));
    }
    blocks.join("\n\n---\n\n")
}

pub fn save_resolver_session(
    db_path: &Path,
    output_dir: &Path,
    subject_title: Option<&str>,
    turns: &[&Turn],
) -> Result<crate::live::storage::SavedLiveSession, String> {
    let transcription = format_session_transcript(turns);
    if transcription.trim().is_empty() {
        return Err("No hay preguntas para guardar.".into());
    }
    let file_name = match subject_title.map(str::trim).filter(|s| !s.is_empty()) {
        Some(title) => format!("Resolución {title}"),
        None => format!(
            "Resolución {}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs())
                .unwrap_or(0)
        ),
    };
    let record = crate::live::storage::LiveSessionRecord {
        file_name,
        duration_secs: 0,
        transcription,
        language: "es".into(),
        save_txt: true,
        output_dir: output_dir.to_path_buf(),
    };
    crate::live::storage::save_transcript(db_path, &record, "resolver-session:")
}

#[cfg(test)]
mod tests;
