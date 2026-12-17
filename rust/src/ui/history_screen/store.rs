//! Consultas paginadas, búsqueda y borrado sobre `transcripciones` en SQLite.

use std::path::Path;
use std::time::{Duration, Instant};

use rusqlite::{Connection, OpenFlags, params};

pub const PAGE_SIZE: usize = 50;

const AUDIO_EXTENSIONS: &[&str] = &["mp3", "wav", "m4a", "flac", "ogg", "mp4", "aac", "opus"];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HistorySummary {
    pub id: i64,
    pub file_path: String,
    pub file_name: String,
    pub duration: String,
    pub language: String,
    pub created_at: String,
    pub has_summary: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HistoryDetail {
    pub id: i64,
    pub file_path: String,
    pub file_name: String,
    pub duration: String,
    pub transcription: String,
    pub summary: String,
    pub language: String,
    pub created_at: String,
}

#[derive(Debug, Clone)]
pub struct HistoryPage {
    pub items: Vec<HistorySummary>,
    pub total_matching: usize,
    pub total_all: usize,
    pub page: usize,
    pub page_size: usize,
    pub query: String,
    pub elapsed_ms: f64,
}

impl HistoryPage {
    pub fn empty(query: String, page: usize, elapsed_ms: f64) -> Self {
        Self {
            items: Vec::new(),
            total_matching: 0,
            total_all: 0,
            page,
            page_size: PAGE_SIZE,
            query,
            elapsed_ms,
        }
    }

    pub fn total_pages(&self) -> usize {
        self.total_matching.div_ceil(self.page_size).max(1)
    }
}

pub fn is_local_audio_file(file_path: &str) -> bool {
    if file_path.is_empty() {
        return false;
    }
    let path = Path::new(file_path);
    let ext_ok = path
        .extension()
        .and_then(|ext| ext.to_str())
        .is_some_and(|ext| AUDIO_EXTENSIONS.iter().any(|allowed| ext.eq_ignore_ascii_case(allowed)));
    ext_ok && path.is_file()
}

fn open_readonly(db_path: &Path) -> Result<Option<Connection>, String> {
    let exists = db_path
        .try_exists()
        .map_err(|err| format!("No se pudo verificar la base de datos: {err}"))?;
    if !exists {
        return Ok(None);
    }
    let conn = Connection::open_with_flags(db_path, OpenFlags::SQLITE_OPEN_READ_ONLY)
        .map_err(|err| format!("No se pudo abrir la base de datos: {err}"))?;
    conn.busy_timeout(Duration::from_millis(150))
        .map_err(|err| format!("Error configurando timeout SQLite: {err}"))?;
    Ok(Some(conn))
}

fn table_exists(conn: &Connection, table: &str) -> Result<bool, String> {
    conn.query_row(
        "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type='table' AND name=?1)",
        [table],
        |row| row.get::<_, bool>(0),
    )
    .map_err(|err| format!("Error consultando esquema SQLite: {err}"))
}

fn escape_like_pattern(raw: &str) -> String {
    let mut out = String::with_capacity(raw.len() + 2);
    out.push('%');
    for ch in raw.chars() {
        if matches!(ch, '%' | '_' | '\\') {
            out.push('\\');
        }
        out.push(ch);
    }
    out.push('%');
    out
}

fn build_fts_query(raw: &str) -> String {
    raw.split_whitespace()
        .map(|tok| {
            let escaped = tok.replace('"', "\"\"");
            format!("\"{escaped}\"*")
        })
        .collect::<Vec<_>>()
        .join(" AND ")
}

pub fn query_page(db_path: &Path, query: &str, page: usize) -> Result<HistoryPage, String> {
    let started = Instant::now();
    let trimmed = query.trim();
    let Some(conn) = open_readonly(db_path)? else {
        return Ok(HistoryPage::empty(
            trimmed.to_owned(),
            0,
            started.elapsed().as_secs_f64() * 1000.0,
        ));
    };
    if !table_exists(&conn, "transcripciones")? {
        return Ok(HistoryPage::empty(
            trimmed.to_owned(),
            0,
            started.elapsed().as_secs_f64() * 1000.0,
        ));
    }

    let total_all: usize = conn
        .query_row("SELECT COUNT(*) FROM transcripciones", [], |row| row.get(0))
        .map_err(|err| format!("Error contando registros: {err}"))?;

    let use_fts = !trimmed.is_empty() && table_exists(&conn, "transcripciones_fts")?;
    let (total_matching, items, effective_page) = if trimmed.is_empty() {
        let total_pages = total_all.div_ceil(PAGE_SIZE).max(1);
        let eff_page = page.min(total_pages - 1);
        let offset = (eff_page * PAGE_SIZE) as i64;
        let rows = query_unfiltered_rows(&conn, PAGE_SIZE as i64, offset)?;
        (total_all, rows, eff_page)
    } else if use_fts {
        let fts_expr = build_fts_query(trimmed);
        let total_matching: usize = conn
            .query_row(
                "SELECT COUNT(*) FROM transcripciones_fts WHERE transcripciones_fts MATCH ?1",
                [&fts_expr],
                |row| row.get(0),
            )
            .map_err(|err| format!("Error contando búsqueda FTS: {err}"))?;
        let total_pages = total_matching.div_ceil(PAGE_SIZE).max(1);
        let eff_page = page.min(total_pages - 1);
        let offset = (eff_page * PAGE_SIZE) as i64;
        let rows = query_fts_rows(&conn, &fts_expr, PAGE_SIZE as i64, offset)?;
        (total_matching, rows, eff_page)
    } else {
        let like = escape_like_pattern(trimmed);
        let total_matching: usize = conn
            .query_row(
                "SELECT COUNT(*) FROM transcripciones
                 WHERE COALESCE(file_name, '') LIKE ?1 ESCAPE '\\'
                    OR COALESCE(transcription, '') LIKE ?1 ESCAPE '\\'
                    OR COALESCE(summary, '') LIKE ?1 ESCAPE '\\'",
                [&like],
                |row| row.get(0),
            )
            .map_err(|err| format!("Error contando búsqueda: {err}"))?;
        let total_pages = total_matching.div_ceil(PAGE_SIZE).max(1);
        let eff_page = page.min(total_pages - 1);
        let offset = (eff_page * PAGE_SIZE) as i64;
        let rows = query_like_rows(&conn, &like, PAGE_SIZE as i64, offset)?;
        (total_matching, rows, eff_page)
    };

    Ok(HistoryPage {
        items,
        total_matching,
        total_all,
        page: effective_page,
        page_size: PAGE_SIZE,
        query: trimmed.to_owned(),
        elapsed_ms: started.elapsed().as_secs_f64() * 1000.0,
    })
}

fn map_summary(row: &rusqlite::Row<'_>) -> rusqlite::Result<HistorySummary> {
    Ok(HistorySummary {
        id: row.get(0)?,
        file_path: row.get(1)?,
        file_name: row.get(2)?,
        duration: row.get(3)?,
        language: row.get(4)?,
        created_at: row.get(5)?,
        has_summary: row.get::<_, i64>(6)? != 0,
    })
}

fn query_unfiltered_rows(
    conn: &Connection,
    limit: i64,
    offset: i64,
) -> Result<Vec<HistorySummary>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT id, COALESCE(file_path, ''), COALESCE(file_name, ''), COALESCE(duration, ''),
                    COALESCE(language, ''), COALESCE(created_at, ''),
                    CASE WHEN COALESCE(TRIM(summary), '') != '' THEN 1 ELSE 0 END
             FROM transcripciones
             ORDER BY created_at DESC, id DESC
             LIMIT ?1 OFFSET ?2",
        )
        .map_err(|err| format!("Error preparando consulta de historial: {err}"))?;
    stmt.query_map(params![limit, offset], map_summary)
        .map_err(|err| format!("Error ejecutando consulta de historial: {err}"))?
        .collect::<rusqlite::Result<Vec<_>>>()
        .map_err(|err| format!("Error leyendo filas de historial: {err}"))
}

fn query_like_rows(
    conn: &Connection,
    like: &str,
    limit: i64,
    offset: i64,
) -> Result<Vec<HistorySummary>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT id, COALESCE(file_path, ''), COALESCE(file_name, ''), COALESCE(duration, ''),
                    COALESCE(language, ''), COALESCE(created_at, ''),
                    CASE WHEN COALESCE(TRIM(summary), '') != '' THEN 1 ELSE 0 END
             FROM transcripciones
             WHERE COALESCE(file_name, '') LIKE ?1 ESCAPE '\\'
                OR COALESCE(transcription, '') LIKE ?1 ESCAPE '\\'
                OR COALESCE(summary, '') LIKE ?1 ESCAPE '\\'
             ORDER BY created_at DESC, id DESC
             LIMIT ?2 OFFSET ?3",
        )
        .map_err(|err| format!("Error preparando búsqueda: {err}"))?;
    stmt.query_map(params![like, limit, offset], map_summary)
        .map_err(|err| format!("Error ejecutando búsqueda: {err}"))?
        .collect::<rusqlite::Result<Vec<_>>>()
        .map_err(|err| format!("Error leyendo resultados: {err}"))
}

fn query_fts_rows(
    conn: &Connection,
    fts_expr: &str,
    limit: i64,
    offset: i64,
) -> Result<Vec<HistorySummary>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT t.id, COALESCE(t.file_path, ''), COALESCE(t.file_name, ''), COALESCE(t.duration, ''),
                    COALESCE(t.language, ''), COALESCE(t.created_at, ''),
                    CASE WHEN COALESCE(TRIM(t.summary), '') != '' THEN 1 ELSE 0 END
             FROM transcripciones t
             JOIN transcripciones_fts f ON f.rowid = t.id
             WHERE transcripciones_fts MATCH ?1
             ORDER BY t.created_at DESC, t.id DESC
             LIMIT ?2 OFFSET ?3",
        )
        .map_err(|err| format!("Error preparando búsqueda FTS: {err}"))?;
    stmt.query_map(params![fts_expr, limit, offset], map_summary)
        .map_err(|err| format!("Error ejecutando búsqueda FTS: {err}"))?
        .collect::<rusqlite::Result<Vec<_>>>()
        .map_err(|err| format!("Error leyendo resultados FTS: {err}"))
}

pub fn fetch_detail(db_path: &Path, id: i64) -> Result<Option<HistoryDetail>, String> {
    let Some(conn) = open_readonly(db_path)? else {
        return Ok(None);
    };
    if !table_exists(&conn, "transcripciones")? {
        return Ok(None);
    }
    let mut stmt = conn
        .prepare(
            "SELECT id, COALESCE(file_path, ''), COALESCE(file_name, ''), COALESCE(duration, ''),
                    COALESCE(transcription, ''), COALESCE(summary, ''),
                    COALESCE(language, ''), COALESCE(created_at, '')
             FROM transcripciones WHERE id = ?1",
        )
        .map_err(|err| format!("Error preparando detalle: {err}"))?;
    let mut rows = stmt
        .query_map([id], |row| {
            Ok(HistoryDetail {
                id: row.get(0)?,
                file_path: row.get(1)?,
                file_name: row.get(2)?,
                duration: row.get(3)?,
                transcription: row.get(4)?,
                summary: row.get(5)?,
                language: row.get(6)?,
                created_at: row.get(7)?,
            })
        })
        .map_err(|err| format!("Error leyendo detalle: {err}"))?;
    match rows.next() {
        Some(Ok(detail)) => Ok(Some(detail)),
        Some(Err(err)) => Err(format!("Error decodificando detalle: {err}")),
        None => Ok(None),
    }
}

pub fn delete_record(db_path: &Path, id: i64, file_path: &str) -> Result<bool, String> {
    let conn = Connection::open(db_path)
        .map_err(|err| format!("No se pudo abrir la base para borrar: {err}"))?;
    conn.busy_timeout(Duration::from_secs(2))
        .map_err(|err| format!("Error configurando timeout SQLite: {err}"))?;
    let deleted = conn
        .execute("DELETE FROM transcripciones WHERE id = ?1", [id])
        .map_err(|err| format!("No se pudo eliminar el registro: {err}"))?;
    if !file_path.is_empty() && table_exists(&conn, "chat_messages")? {
        conn.execute(
            "DELETE FROM chat_messages WHERE file_path = ?1",
            [file_path],
        )
        .map_err(|err| format!("No se pudieron eliminar los mensajes del chat: {err}"))?;
    }
    Ok(deleted > 0)
}
