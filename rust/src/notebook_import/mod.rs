//! Importación de cuadernos de NotebookLM al índice local SQLite FTS5.

pub mod cli;
pub mod ingest;
pub mod runner;

#[cfg(test)]
mod tests;

use std::collections::BTreeMap;
use std::fmt;
use std::path::Path;
use std::sync::atomic::AtomicBool;

use diesel::SqliteConnection;
use serde::Serialize;

use crate::db;
use crate::rag::catalog::index_path;

use self::cli::NlmClient;
use self::ingest::{ingest_with_pause, register_local_subject, sleep_cancellable};

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct NotebookRef {
    pub id: String,
    pub title: String,
    pub source_count: usize,
}

impl NotebookRef {
    pub fn label(&self) -> String {
        if self.source_count > 0 {
            format!("{} · {} fuentes", self.title, self.source_count)
        } else {
            self.title.clone()
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ProfileRef {
    pub name: String,
    pub email: String,
}

impl ProfileRef {
    pub fn label(&self) -> String {
        if self.email.is_empty() {
            self.name.clone()
        } else {
            format!("{} ({})", self.email, self.name)
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ImportProgress {
    pub stage: String,
    pub current: usize,
    pub total: usize,
}

#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize)]
pub struct IngestResult {
    pub fetched: usize,
    pub reused: usize,
    pub failed: usize,
    pub retained: usize,
    pub sources: usize,
    pub available: usize,
    pub source_chars: usize,
    pub chunks: usize,
    pub embeddings: usize,
    pub errors: BTreeMap<String, usize>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SourceError {
    pub reason: String,
    pub retryable: bool,
}

impl SourceError {
    pub fn new(reason: impl Into<String>, retryable: bool) -> Self {
        Self {
            reason: reason.into(),
            retryable,
        }
    }
}

impl fmt::Display for SourceError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.reason)
    }
}

impl std::error::Error for SourceError {}

#[derive(Debug)]
pub enum ImportError {
    InvalidInput(String),
    Cli(String),
    Source(SourceError),
    Sqlite(diesel::result::Error),
    Io(std::io::Error),
    Cancelled,
}

impl fmt::Display for ImportError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidInput(msg) | Self::Cli(msg) => f.write_str(msg),
            Self::Source(err) => write!(f, "{err}"),
            Self::Sqlite(err) => write!(f, "Error de base de datos: {err}"),
            Self::Io(err) => write!(f, "Error de archivo: {err}"),
            Self::Cancelled => f.write_str("Importación cancelada."),
        }
    }
}

impl std::error::Error for ImportError {}

impl From<SourceError> for ImportError {
    fn from(err: SourceError) -> Self {
        Self::Source(err)
    }
}

impl From<diesel::result::Error> for ImportError {
    fn from(err: diesel::result::Error) -> Self {
        Self::Sqlite(err)
    }
}

impl From<std::io::Error> for ImportError {
    fn from(err: std::io::Error) -> Self {
        Self::Io(err)
    }
}

pub struct ImportRequest<'a> {
    pub profile: &'a str,
    pub notebook_id: &'a str,
    pub title: &'a str,
    pub refresh: bool,
    pub root: Option<&'a Path>,
}

pub fn import_notebook(
    client: &NlmClient,
    req: &ImportRequest<'_>,
    cancel: &AtomicBool,
    on_progress: &mut dyn FnMut(ImportProgress),
) -> Result<IngestResult, ImportError> {
    let clean_title = req.title.trim();
    let path = index_path(req.profile, req.notebook_id, req.root).ok_or_else(|| {
        ImportError::InvalidInput(
            "Seleccioná un cuaderno válido del catálogo del perfil activo.".into(),
        )
    })?;
    if req.profile != req.profile.trim() || clean_title.is_empty() {
        return Err(ImportError::InvalidInput(
            "Seleccioná un cuaderno válido del catálogo del perfil activo.".into(),
        ));
    }
    let parent = path.parent().ok_or_else(|| {
        ImportError::InvalidInput("Ruta de índice inválida.".into())
    })?;
    std::fs::create_dir_all(parent)?;
    let mut conn: SqliteConnection = db::connect(&path)?;
    let result = ingest_with_pause(
        &mut conn,
        |action, identifier| {
            client.fetch_source_json(action, identifier, req.notebook_id, req.profile, cancel)
        },
        |secs| sleep_cancellable(secs, cancel),
        req.notebook_id,
        req.refresh,
        false,
        cancel,
        on_progress,
    )?;
    if result.chunks > 0 {
        register_local_subject(parent, req.notebook_id, clean_title)?;
    }
    Ok(result)
}
