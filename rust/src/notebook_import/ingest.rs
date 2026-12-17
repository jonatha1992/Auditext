//! Ingesta e indexación incremental SQLite FTS5 con paridad exacta con Python.

use std::collections::{BTreeMap, HashSet};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;
use std::time::{Duration, Instant};

use diesel::prelude::*;
use diesel::result::QueryResult;
use diesel::sqlite::SqliteConnection;
use diesel::upsert::excluded;
use serde_json::Value;

use crate::db;
use crate::db::fts;
use crate::db::schema::{chunk, embedding, notebook, source};
use crate::rag::catalog::is_canonical_uuid;

use super::{ImportError, ImportProgress, IngestResult, SourceError};

pub const DEFAULT_PASSAGE_SIZE: usize = 900;
pub const DEFAULT_PASSAGE_OVERLAP: usize = 160;
const RETRY_DELAYS_SECS: [f64; 3] = [0.0, 1.5, 4.0];

pub fn passages(text: &str, size: usize, overlap: usize) -> Vec<String> {
    let chars: Vec<char> = text.chars().collect();
    let total = chars.len();
    let mut out = Vec::new();
    let mut start = 0usize;
    while start < total {
        let mut end = (start + size).min(total);
        if end < total {
            let window_start = end.saturating_sub(100);
            let mut boundary: Option<usize> = None;
            for sep in ['\n', ' ', '\t'] {
                if let Some(rel) = chars[window_start..end].iter().rposition(|&c| c == sep) {
                    let pos = window_start + rel;
                    boundary = Some(boundary.map_or(pos, |prev| prev.max(pos)));
                }
            }
            if let Some(pos) = boundary
                && pos > start
            {
                end = pos;
            }
        }
        let fragment: String = chars[start..end].iter().collect();
        let trimmed = fragment.trim();
        if !trimmed.is_empty() {
            out.push(trimmed.to_string());
        }
        if end == total {
            break;
        }
        start = end.saturating_sub(overlap);
        while start < end && !chars[start].is_whitespace() {
            start += 1;
        }
    }
    out
}

/// Serializa JSON con claves ordenadas y separadores `(", ", ": ")`,
/// igual a `json.dumps(row, ensure_ascii=False, sort_keys=True)` de Python.
pub fn canonical_json(value: &Value) -> String {
    let mut out = String::new();
    write_canonical_json(value, &mut out);
    out
}

fn write_canonical_json(value: &Value, out: &mut String) {
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) => out.push_str(&n.to_string()),
        Value::String(s) => {
            out.push_str(&serde_json::to_string(s).expect("string json"));
        }
        Value::Array(items) => {
            out.push('[');
            for (idx, item) in items.iter().enumerate() {
                if idx > 0 {
                    out.push_str(", ");
                }
                write_canonical_json(item, out);
            }
            out.push(']');
        }
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            out.push('{');
            for (idx, key) in keys.iter().enumerate() {
                if idx > 0 {
                    out.push_str(", ");
                }
                out.push_str(&serde_json::to_string(key).expect("key json"));
                out.push_str(": ");
                write_canonical_json(&map[*key], out);
            }
            out.push('}');
        }
    }
}

pub fn sleep_cancellable(secs: f64, cancel: &AtomicBool) {
    if secs <= 0.0 {
        return;
    }
    let target = Duration::from_secs_f64(secs);
    let start = Instant::now();
    while start.elapsed() < target && !cancel.load(Ordering::Relaxed) {
        let remaining = target.saturating_sub(start.elapsed());
        thread::sleep(remaining.min(Duration::from_millis(25)));
    }
}

#[allow(clippy::too_many_arguments)]
pub fn ingest_with_pause<F, P>(
    conn: &mut SqliteConnection,
    mut fetch: F,
    mut pause: P,
    notebook: &str,
    refresh: bool,
    prune_missing: bool,
    cancel: &AtomicBool,
    on_progress: &mut dyn FnMut(ImportProgress),
) -> Result<IngestResult, ImportError>
where
    F: FnMut(&str, &str) -> Result<Value, SourceError>,
    P: FnMut(f64),
{
    fts::ensure_notebook_schema(conn)?;
    if cancel.load(Ordering::Relaxed) {
        return Err(ImportError::Cancelled);
    }
    on_progress(ImportProgress {
        stage: "Consultando fuentes del cuaderno…".into(),
        current: 0,
        total: 0,
    });
    let rows_val = fetch("list", notebook)?;
    if cancel.load(Ordering::Relaxed) {
        return Err(ImportError::Cancelled);
    }
    let rows = rows_val
        .as_array()
        .filter(|arr| !arr.is_empty())
        .ok_or_else(|| SourceError::new("Catálogo de fuentes vacío o inválido", false))?;

    let mut ids = HashSet::with_capacity(rows.len());
    for row in rows {
        let Some(key) = row.as_object().and_then(|o| o.get("id")).and_then(Value::as_str) else {
            return Err(SourceError::new("Catálogo de fuentes inválido", false).into());
        };
        if !is_canonical_uuid(key) || !ids.insert(key.to_string()) {
            return Err(SourceError::new("Catálogo de fuentes inválido", false).into());
        }
    }

    if prune_missing {
        conn.transaction::<_, diesel::result::Error, _>(|tx| {
            let existing: Vec<String> = source::table.select(source::id).load(tx)?;
            for old in existing {
                if !ids.contains(&old) {
                    diesel::delete(chunk::table.filter(chunk::source_id.eq(&old))).execute(tx)?;
                    diesel::delete(source::table.filter(source::id.eq(&old))).execute(tx)?;
                }
            }
            Ok(())
        })?;
    }

    let mut fetched = 0usize;
    let mut reused = 0usize;
    let mut failed = 0usize;
    let mut retained = 0usize;
    let total = rows.len();

    for (index, row) in rows.iter().enumerate() {
        if cancel.load(Ordering::Relaxed) {
            return Err(ImportError::Cancelled);
        }
        let key = row["id"].as_str().expect("validated id");
        on_progress(ImportProgress {
            stage: format!("Procesando fuente {} de {total}…", index + 1),
            current: index,
            total,
        });
        let metadata = canonical_json(row);
        let previous: Option<(String, String)> = source::table
            .filter(source::id.eq(key))
            .select((source::metadata, source::state))
            .first::<(String, String)>(conn)
            .optional()?;
        if !refresh && previous.as_ref().is_some_and(|(m, s)| m == &metadata && s == "ok") {
            reused += 1;
            continue;
        }

        for (attempt_idx, delay) in RETRY_DELAYS_SECS.iter().enumerate() {
            let attempt = (attempt_idx + 1) as i64;
            pause(*delay);
            if cancel.load(Ordering::Relaxed) {
                return Err(ImportError::Cancelled);
            }
            let text_res = fetch("content", key).and_then(|data| {
                let text = data
                    .as_object()
                    .and_then(|o| o.get("content"))
                    .and_then(Value::as_str)
                    .map(str::to_owned);
                match text {
                    Some(t) if !t.trim().is_empty() => Ok(t),
                    _ => Err(SourceError::new("contenido vacío o inválido", false)),
                }
            });
            match text_res {
                Err(err) => {
                    if cancel.load(Ordering::Relaxed) {
                        return Err(ImportError::Cancelled);
                    }
                    if err.retryable && attempt < 3 {
                        continue;
                    }
                    conn.transaction::<_, diesel::result::Error, _>(|tx| {
                        diesel::insert_into(source::table)
                            .values((
                                source::id.eq(key),
                                source::metadata.eq(metadata.as_str()),
                                source::state.eq("failed"),
                                source::attempts.eq(attempt),
                                source::error.eq(Some(err.reason.as_str())),
                            ))
                            .on_conflict(source::id)
                            .do_update()
                            .set((
                                source::metadata.eq(excluded(source::metadata)),
                                source::state.eq("failed"),
                                source::attempts.eq(source::attempts + excluded(source::attempts)),
                                source::error.eq(excluded(source::error)),
                            ))
                            .execute(tx)?;
                        Ok(())
                    })?;
                    failed += 1;
                    let has_chars = source::table
                        .filter(source::id.eq(key))
                        .select(source::chars)
                        .first::<Option<i64>>(conn)?
                        .is_some();
                    if has_chars {
                        retained += 1;
                    }
                    break;
                }
                Ok(text) => {
                    let char_count = text.chars().count() as i64;
                    let new_passages = passages(&text, DEFAULT_PASSAGE_SIZE, DEFAULT_PASSAGE_OVERLAP);
                    drop(text);
                    conn.transaction::<_, diesel::result::Error, _>(|tx| {
                        diesel::insert_into(source::table)
                            .values((
                                source::id.eq(key),
                                source::metadata.eq(metadata.as_str()),
                                source::state.eq("ok"),
                                source::attempts.eq(attempt),
                                source::error.eq(None::<&str>),
                                source::chars.eq(Some(char_count)),
                            ))
                            .on_conflict(source::id)
                            .do_update()
                            .set((
                                source::metadata.eq(excluded(source::metadata)),
                                source::state.eq("ok"),
                                source::attempts.eq(source::attempts + excluded(source::attempts)),
                                source::error.eq(None::<&str>),
                                source::chars.eq(excluded(source::chars)),
                            ))
                            .execute(tx)?;
                        let stored: Vec<String> = chunk::table
                            .filter(chunk::source_id.eq(key))
                            .order(chunk::ordinal)
                            .select(chunk::text)
                            .load(tx)?;
                        if stored != new_passages {
                            diesel::delete(chunk::table.filter(chunk::source_id.eq(key)))
                                .execute(tx)?;
                            for (ord, part) in new_passages.iter().enumerate() {
                                diesel::insert_into(chunk::table)
                                    .values((
                                        chunk::source_id.eq(key),
                                        chunk::ordinal.eq(ord as i64),
                                        chunk::text.eq(part.as_str()),
                                    ))
                                    .execute(tx)?;
                            }
                        }
                        Ok(())
                    })?;
                    fetched += 1;
                    break;
                }
            }
        }
    }

    on_progress(ImportProgress {
        stage: "Importación finalizada.".into(),
        current: total,
        total,
    });
    let mut result = counts(conn)?;
    result.fetched = fetched;
    result.reused = reused;
    result.failed = failed;
    result.retained = retained;
    Ok(result)
}

pub fn counts(conn: &mut SqliteConnection) -> QueryResult<IngestResult> {
    let sources: i64 = source::table.count().get_result(conn)?;
    let available: i64 = source::table
        .select(diesel::dsl::count(source::chars))
        .first(conn)?;
    let source_chars: i64 = source::table
        .filter(source::chars.is_not_null())
        .select(source::chars)
        .load::<Option<i64>>(conn)?
        .into_iter()
        .flatten()
        .sum();
    let chunks: i64 = chunk::table.count().get_result(conn)?;
    let embeddings: i64 = embedding::table.count().get_result(conn)?;
    let mut errors = BTreeMap::new();
    let rows: Vec<(Option<String>, i64)> = source::table
        .filter(source::error.is_not_null())
        .group_by(source::error)
        .select((source::error, diesel::dsl::count(source::id)))
        .load(conn)?;
    for (msg, cnt) in rows {
        if let Some(msg) = msg {
            errors.insert(msg, cnt as usize);
        }
    }
    Ok(IngestResult {
        sources: sources as usize,
        available: available as usize,
        source_chars: source_chars as usize,
        chunks: chunks as usize,
        embeddings: embeddings as usize,
        errors,
        ..Default::default()
    })
}

pub fn register_local_subject(
    directory: &Path,
    notebook_id: &str,
    title: &str,
) -> QueryResult<()> {
    let mut conn = db::connect(&directory.join("catalog.sqlite3"))?;
    conn.transaction::<_, diesel::result::Error, _>(|tx| {
        fts::ensure_notebook_table(tx)?;
        let current: Option<String> = notebook::table
            .filter(notebook::id.eq(notebook_id))
            .select(notebook::title)
            .first::<String>(tx)
            .optional()?;
        match current {
            None => {
                diesel::insert_into(notebook::table)
                    .values((notebook::id.eq(notebook_id), notebook::title.eq(title)))
                    .execute(tx)?;
            }
            Some(existing) if existing != title => {
                diesel::update(notebook::table.filter(notebook::id.eq(notebook_id)))
                    .set(notebook::title.eq(title))
                    .execute(tx)?;
            }
            Some(_) => {}
        }
        Ok(())
    })
}
