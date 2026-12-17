//! Ingesta e indexación incremental SQLite FTS5 con paridad exacta con Python.

use std::collections::{BTreeMap, HashSet};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;
use std::time::{Duration, Instant};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::Value;

use crate::rag::catalog::is_canonical_uuid;

use super::{ImportError, ImportProgress, IngestResult, SourceError};

pub const DEFAULT_PASSAGE_SIZE: usize = 900;
pub const DEFAULT_PASSAGE_OVERLAP: usize = 160;
const RETRY_DELAYS_SECS: [f64; 3] = [0.0, 1.5, 4.0];

pub const SCHEMA: &str = "
CREATE TABLE IF NOT EXISTS source(
    id TEXT PRIMARY KEY, metadata TEXT NOT NULL, state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, error TEXT, chars INTEGER
);
CREATE TABLE IF NOT EXISTS chunk(
    id INTEGER PRIMARY KEY AUTOINCREMENT, source_id TEXT NOT NULL REFERENCES source(id),
    ordinal INTEGER NOT NULL, text TEXT NOT NULL, UNIQUE(source_id, ordinal)
);
CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(
    text, content='chunk', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS chunk_insert AFTER INSERT ON chunk BEGIN
    INSERT INTO chunk_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunk_delete AFTER DELETE ON chunk BEGIN
    INSERT INTO chunk_fts(chunk_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TABLE IF NOT EXISTS embedding(
    chunk_id INTEGER PRIMARY KEY REFERENCES chunk(id) ON DELETE CASCADE,
    model TEXT NOT NULL, vector BLOB NOT NULL
);
";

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
    conn: &mut Connection,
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
    conn.execute_batch("PRAGMA foreign_keys=ON;")?;
    conn.execute_batch(SCHEMA)?;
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
        let tx = conn.transaction()?;
        let existing: Vec<String> = {
            let mut stmt = tx.prepare("SELECT id FROM source")?;
            let mapped = stmt.query_map([], |row| row.get::<_, String>(0))?;
            mapped.collect::<Result<Vec<_>, _>>()?
        };
        for old in existing {
            if !ids.contains(&old) {
                tx.execute("DELETE FROM chunk WHERE source_id=?1", [&old])?;
                tx.execute("DELETE FROM source WHERE id=?1", [&old])?;
            }
        }
        tx.commit()?;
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
        let previous: Option<(String, String)> = conn
            .query_row(
                "SELECT metadata, state FROM source WHERE id=?1",
                [key],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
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
                    let tx = conn.transaction()?;
                    tx.execute(
                        "INSERT INTO source(id,metadata,state,attempts,error) VALUES (?1,?2,'failed',?3,?4)
                         ON CONFLICT(id) DO UPDATE SET metadata=excluded.metadata,state='failed',
                         attempts=source.attempts+excluded.attempts,error=excluded.error",
                        params![key, metadata, attempt, err.reason],
                    )?;
                    tx.commit()?;
                    failed += 1;
                    let has_chars: i64 = conn.query_row(
                        "SELECT chars IS NOT NULL FROM source WHERE id=?1",
                        [key],
                        |r| r.get(0),
                    )?;
                    if has_chars != 0 {
                        retained += 1;
                    }
                    break;
                }
                Ok(text) => {
                    let char_count = text.chars().count() as i64;
                    let new_passages = passages(&text, DEFAULT_PASSAGE_SIZE, DEFAULT_PASSAGE_OVERLAP);
                    drop(text);
                    let tx = conn.transaction()?;
                    tx.execute(
                        "INSERT INTO source VALUES (?1,?2,'ok',?3,NULL,?4) ON CONFLICT(id) DO UPDATE SET
                         metadata=excluded.metadata,state='ok',attempts=source.attempts+excluded.attempts,
                         error=NULL,chars=excluded.chars",
                        params![key, metadata, attempt, char_count],
                    )?;
                    let stored: Vec<String> = {
                        let mut stmt = tx.prepare(
                            "SELECT text FROM chunk WHERE source_id=?1 ORDER BY ordinal",
                        )?;
                        let mapped = stmt.query_map([key], |r| r.get::<_, String>(0))?;
                        mapped.collect::<Result<Vec<_>, _>>()?
                    };
                    if stored != new_passages {
                        tx.execute("DELETE FROM chunk WHERE source_id=?1", [key])?;
                        let mut insert = tx.prepare(
                            "INSERT INTO chunk(source_id,ordinal,text) VALUES (?1,?2,?3)",
                        )?;
                        for (ord, part) in new_passages.iter().enumerate() {
                            insert.execute(params![key, ord as i64, part])?;
                        }
                    }
                    tx.commit()?;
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

pub fn counts(conn: &Connection) -> rusqlite::Result<IngestResult> {
    let (sources, available, source_chars): (i64, i64, i64) = conn.query_row(
        "SELECT COUNT(*), COUNT(chars), COALESCE(SUM(chars), 0) FROM source",
        [],
        |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
    )?;
    let chunks: i64 = conn.query_row("SELECT COUNT(*) FROM chunk", [], |r| r.get(0))?;
    let embeddings: i64 = conn.query_row("SELECT COUNT(*) FROM embedding", [], |r| r.get(0))?;
    let mut stmt = conn.prepare(
        "SELECT error, COUNT(*) FROM source WHERE error IS NOT NULL GROUP BY error",
    )?;
    let mut errors = BTreeMap::new();
    for row in stmt.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?)))? {
        let (msg, cnt) = row?;
        errors.insert(msg, cnt as usize);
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
) -> rusqlite::Result<()> {
    let mut conn = Connection::open(directory.join("catalog.sqlite3"))?;
    let tx = conn.transaction()?;
    tx.execute(
        "CREATE TABLE IF NOT EXISTS notebook (id TEXT PRIMARY KEY, title TEXT NOT NULL)",
        [],
    )?;
    tx.execute(
        "INSERT INTO notebook(id, title) VALUES (?1, ?2)
         ON CONFLICT(id) DO UPDATE SET title=excluded.title
         WHERE notebook.title <> excluded.title",
        params![notebook_id, title],
    )?;
    tx.commit()?;
    Ok(())
}
