//! Consultas paginadas, búsqueda y borrado sobre `transcripciones` en SQLite.

use std::path::Path;
use std::time::Instant;

use diesel::prelude::*;
use diesel::result::Error as DieselError;
use diesel::sqlite::SqliteConnection;

use crate::db;
use crate::db::fts;
use crate::db::schema::chat_messages::dsl as c;
use crate::db::schema::transcripciones::dsl as t;

pub const PAGE_SIZE: usize = 50;

const AUDIO_EXTENSIONS: &[&str] = &["mp3", "wav", "m4a", "flac", "ogg", "mp4", "aac", "opus"];

type SummaryRow = (
    i64,
    Option<String>,
    Option<String>,
    Option<String>,
    Option<String>,
    Option<String>,
    Option<String>,
);

type DetailRow = (
    i64,
    Option<String>,
    Option<String>,
    Option<String>,
    Option<String>,
    Option<String>,
    Option<String>,
    Option<String>,
);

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

fn open_readonly(db_path: &Path) -> Result<Option<SqliteConnection>, String> {
    let exists = db_path
        .try_exists()
        .map_err(|err| format!("No se pudo verificar la base de datos: {err}"))?;
    if !exists {
        return Ok(None);
    }
    let conn = db::open_read_only(db_path)
        .map_err(|err| format!("No se pudo abrir la base de datos: {err}"))?;
    Ok(Some(conn))
}

fn missing_table(err: &DieselError, table: &str) -> bool {
    matches!(
        err,
        DieselError::DatabaseError(_, info)
            if info.message().contains(&format!("no such table: {table}"))
    )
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

fn to_summary(row: SummaryRow) -> HistorySummary {
    HistorySummary {
        id: row.0,
        file_path: row.1.unwrap_or_default(),
        file_name: row.2.unwrap_or_default(),
        duration: row.3.unwrap_or_default(),
        language: row.4.unwrap_or_default(),
        created_at: row.5.unwrap_or_default(),
        has_summary: row
            .6
            .is_some_and(|summary| !summary.trim_matches(' ').is_empty()),
    }
}

pub fn query_page(db_path: &Path, query: &str, page: usize) -> Result<HistoryPage, String> {
    let started = Instant::now();
    let trimmed = query.trim();
    let elapsed = || started.elapsed().as_secs_f64() * 1000.0;
    let Some(mut conn) = open_readonly(db_path)? else {
        return Ok(HistoryPage::empty(trimmed.to_owned(), 0, elapsed()));
    };
    let total_all = match t::transcripciones.count().get_result::<i64>(&mut conn) {
        Ok(total) => total as usize,
        Err(err) if missing_table(&err, "transcripciones") => {
            return Ok(HistoryPage::empty(trimmed.to_owned(), 0, elapsed()));
        }
        Err(err) => return Err(format!("Error contando registros: {err}")),
    };

    let (total_matching, items, effective_page) = if trimmed.is_empty() {
        let total_pages = total_all.div_ceil(PAGE_SIZE).max(1);
        let eff_page = page.min(total_pages - 1);
        let offset = (eff_page * PAGE_SIZE) as i64;
        let rows = query_unfiltered_rows(&mut conn, PAGE_SIZE as i64, offset)?;
        (total_all, rows, eff_page)
    } else if let Some(result) = query_fts_page(&mut conn, trimmed, page)? {
        result
    } else {
        query_like_page(&mut conn, trimmed, page)?
    };

    Ok(HistoryPage {
        items,
        total_matching,
        total_all,
        page: effective_page,
        page_size: PAGE_SIZE,
        query: trimmed.to_owned(),
        elapsed_ms: elapsed(),
    })
}

fn query_fts_page(
    conn: &mut SqliteConnection,
    trimmed: &str,
    page: usize,
) -> Result<Option<(usize, Vec<HistorySummary>, usize)>, String> {
    let expr = fts::history_match_expr(trimmed);
    let total_matching = match fts::count_history_matches(conn, &expr) {
        Ok(total) => total as usize,
        Err(err) if missing_table(&err, "transcripciones_fts") => return Ok(None),
        Err(err) => return Err(format!("Error contando búsqueda FTS: {err}")),
    };
    let total_pages = total_matching.div_ceil(PAGE_SIZE).max(1);
    let eff_page = page.min(total_pages - 1);
    let offset = (eff_page * PAGE_SIZE) as i64;
    let ids = fts::history_matching_ids(conn, &expr)
        .map_err(|err| format!("Error ejecutando búsqueda FTS: {err}"))?;
    let rows = t::transcripciones
        .select((
            t::id,
            t::file_path,
            t::file_name,
            t::duration,
            t::language,
            t::created_at,
            t::summary,
        ))
        .filter(t::id.eq_any(ids))
        .order((t::created_at.desc(), t::id.desc()))
        .limit(PAGE_SIZE as i64)
        .offset(offset)
        .load::<SummaryRow>(conn)
        .map(|rows| rows.into_iter().map(to_summary).collect())
        .map_err(|err| format!("Error leyendo resultados FTS: {err}"))?;
    Ok(Some((total_matching, rows, eff_page)))
}

fn query_like_page(
    conn: &mut SqliteConnection,
    trimmed: &str,
    page: usize,
) -> Result<(usize, Vec<HistorySummary>, usize), String> {
    let like = escape_like_pattern(trimmed);
    let total_matching = t::transcripciones
        .filter(
            t::file_name
                .assume_not_null()
                .like(like.as_str())
                .escape('\\')
                .or(t::transcription
                    .assume_not_null()
                    .like(like.as_str())
                    .escape('\\'))
                .or(t::summary
                    .assume_not_null()
                    .like(like.as_str())
                    .escape('\\')),
        )
        .count()
        .get_result::<i64>(conn)
        .map_err(|err| format!("Error contando búsqueda: {err}"))? as usize;
    let total_pages = total_matching.div_ceil(PAGE_SIZE).max(1);
    let eff_page = page.min(total_pages - 1);
    let offset = (eff_page * PAGE_SIZE) as i64;
    let rows = t::transcripciones
        .select((
            t::id,
            t::file_path,
            t::file_name,
            t::duration,
            t::language,
            t::created_at,
            t::summary,
        ))
        .filter(
            t::file_name
                .assume_not_null()
                .like(like.as_str())
                .escape('\\')
                .or(t::transcription
                    .assume_not_null()
                    .like(like.as_str())
                    .escape('\\'))
                .or(t::summary
                    .assume_not_null()
                    .like(like.as_str())
                    .escape('\\')),
        )
        .order((t::created_at.desc(), t::id.desc()))
        .limit(PAGE_SIZE as i64)
        .offset(offset)
        .load::<SummaryRow>(conn)
        .map(|rows| rows.into_iter().map(to_summary).collect())
        .map_err(|err| format!("Error leyendo resultados: {err}"))?;
    Ok((total_matching, rows, eff_page))
}

fn query_unfiltered_rows(
    conn: &mut SqliteConnection,
    limit: i64,
    offset: i64,
) -> Result<Vec<HistorySummary>, String> {
    t::transcripciones
        .select((
            t::id,
            t::file_path,
            t::file_name,
            t::duration,
            t::language,
            t::created_at,
            t::summary,
        ))
        .order((t::created_at.desc(), t::id.desc()))
        .limit(limit)
        .offset(offset)
        .load::<SummaryRow>(conn)
        .map(|rows| rows.into_iter().map(to_summary).collect())
        .map_err(|err| format!("Error ejecutando consulta de historial: {err}"))
}

pub fn fetch_detail(db_path: &Path, id: i64) -> Result<Option<HistoryDetail>, String> {
    let Some(mut conn) = open_readonly(db_path)? else {
        return Ok(None);
    };
    let detail = t::transcripciones
        .select((
            t::id,
            t::file_path,
            t::file_name,
            t::duration,
            t::transcription,
            t::summary,
            t::language,
            t::created_at,
        ))
        .filter(t::id.eq(id))
        .first::<DetailRow>(&mut conn)
        .optional();
    let row = match detail {
        Ok(row) => row,
        Err(err) if missing_table(&err, "transcripciones") => return Ok(None),
        Err(err) => return Err(format!("Error leyendo detalle: {err}")),
    };
    Ok(row.map(|row| HistoryDetail {
        id: row.0,
        file_path: row.1.unwrap_or_default(),
        file_name: row.2.unwrap_or_default(),
        duration: row.3.unwrap_or_default(),
        transcription: row.4.unwrap_or_default(),
        summary: row.5.unwrap_or_default(),
        language: row.6.unwrap_or_default(),
        created_at: row.7.unwrap_or_default(),
    }))
}

pub fn delete_record(db_path: &Path, id: i64, file_path: &str) -> Result<bool, String> {
    let mut conn = db::open(db_path)
        .map_err(|err| format!("No se pudo abrir la base para borrar: {err}"))?;
    let deleted = diesel::delete(t::transcripciones.filter(t::id.eq(id)))
        .execute(&mut conn)
        .map_err(|err| format!("No se pudo eliminar el registro: {err}"))?;
    if !file_path.is_empty() {
        let result =
            diesel::delete(c::chat_messages.filter(c::file_path.eq(file_path))).execute(&mut conn);
        if let Err(err) = result
            && !missing_table(&err, "chat_messages")
        {
            return Err(format!(
                "No se pudieron eliminar los mensajes del chat: {err}"
            ));
        }
    }
    Ok(deleted > 0)
}
