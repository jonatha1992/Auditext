//! Módulo RAG local para resolver contexto de estudio desde SQLite.

use std::path::Path;
use std::time::Duration;

use diesel::SqliteConnection;
use diesel::result::QueryResult;

use crate::db;

pub mod catalog;
pub mod lexical;
pub mod tokenize;

#[cfg(test)]
mod tests;

pub use catalog::{SqliteMaterial, SubjectRef};
pub use tokenize::select_context;

pub fn open_index_readonly(path: &Path) -> QueryResult<SqliteConnection> {
    let mut conn = db::open_read_only(path)?;
    conn.set_busy_timeout(Duration::from_millis(50));
    Ok(conn)
}

#[derive(Debug)]
pub enum RagError {
    Diesel(diesel::result::Error),
    InvalidScope,
}

impl std::fmt::Display for RagError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Diesel(err) => write!(f, "sqlite error: {err}"),
            Self::InvalidScope => write!(f, "invalid profile or notebook id"),
        }
    }
}

impl std::error::Error for RagError {}

impl From<diesel::result::Error> for RagError {
    fn from(err: diesel::result::Error) -> Self {
        Self::Diesel(err)
    }
}

pub trait MaterialRetriever: Send + Sync {
    fn retrieve(&self, question: &str, budget: usize) -> String;

    fn fallback(&self) -> &str {
        ""
    }
}

/// Resolves the context block for the coach prompt, mirroring `interview_live.coach_assist`.
/// Returns `None` when neither local retrieval nor fallback text has content.
pub fn resolve_prompt_context(
    retriever: &dyn MaterialRetriever,
    question: &str,
    budget: usize,
) -> Option<String> {
    let local = retriever.retrieve(question, budget);
    if !local.is_empty() {
        return Some(local);
    }
    let fallback = retriever.fallback().trim();
    if fallback.is_empty() {
        return None;
    }
    let selected = select_context(fallback, question, budget);
    if selected.is_empty() {
        None
    } else {
        Some(selected)
    }
}
