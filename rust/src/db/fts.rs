use diesel::connection::SimpleConnection;
use diesel::prelude::*;
use diesel::result::QueryResult;
use diesel::sql_types::{BigInt, Text};
use diesel::sqlite::SqliteConnection;

// Esquema compartido con Python (tablas source/chunk/embedding, triggers y FTS5 se replican con el mismo DDL).
pub const NOTEBOOK_SCHEMA: &str = "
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

const NOTEBOOK_TABLE_SCHEMA: &str = "CREATE TABLE IF NOT EXISTS notebook (id TEXT PRIMARY KEY, title TEXT NOT NULL)";

pub fn ensure_notebook_schema(conn: &mut SqliteConnection) -> QueryResult<()> {
    diesel::sql_query("PRAGMA foreign_keys=ON").execute(conn)?;
    conn.batch_execute(NOTEBOOK_SCHEMA)?;
    Ok(())
}

pub fn ensure_notebook_table(conn: &mut SqliteConnection) -> QueryResult<()> {
    conn.batch_execute(NOTEBOOK_TABLE_SCHEMA)?;
    Ok(())
}

#[derive(QueryableByName)]
struct ChunkRow {
    #[diesel(sql_type = BigInt)]
    #[allow(dead_code)]
    rowid: i64,
}

#[derive(QueryableByName)]
struct RowId {
    #[diesel(sql_type = BigInt)]
    rowid: i64,
}

#[derive(QueryableByName)]
struct Count {
    #[diesel(sql_type = BigInt)]
    count: i64,
}

pub fn ensure_chunk_fts(conn: &mut SqliteConnection) -> QueryResult<()> {
    diesel::sql_query("SELECT rowid FROM chunk_fts LIMIT 0").load::<ChunkRow>(conn)?;
    Ok(())
}

pub fn history_match_expr(raw: &str) -> String {
    raw.split_whitespace()
        .map(|tok| {
            let escaped = tok.replace('"', "\"\"");
            format!("\"{escaped}\"*")
        })
        .collect::<Vec<_>>()
        .join(" AND ")
}

pub fn count_history_matches(conn: &mut SqliteConnection, expr: &str) -> QueryResult<i64> {
    diesel::sql_query(
        "SELECT COUNT(*) AS count FROM transcripciones_fts WHERE transcripciones_fts MATCH ?",
    )
    .bind::<Text, _>(expr)
    .get_result::<Count>(conn)
    .map(|row| row.count)
}

pub fn history_matching_ids(conn: &mut SqliteConnection, expr: &str) -> QueryResult<Vec<i64>> {
    diesel::sql_query("SELECT rowid FROM transcripciones_fts WHERE transcripciones_fts MATCH ?")
        .bind::<Text, _>(expr)
        .load::<RowId>(conn)
        .map(|rows| rows.into_iter().map(|row| row.rowid).collect())
}

pub fn chunk_ranked_ids(
    conn: &mut SqliteConnection,
    expr: &str,
    limit: usize,
) -> QueryResult<Vec<i64>> {
    diesel::sql_query(
        "SELECT rowid FROM chunk_fts WHERE chunk_fts MATCH ? ORDER BY rank, rowid LIMIT ?",
    )
    .bind::<Text, _>(expr)
    .bind::<BigInt, _>(limit as i64)
    .load::<RowId>(conn)
    .map(|rows| rows.into_iter().map(|row| row.rowid).collect())
}

pub fn chunk_doc_freq(conn: &mut SqliteConnection, expr: &str) -> QueryResult<i64> {
    diesel::sql_query("SELECT count(*) AS count FROM chunk_fts WHERE chunk_fts MATCH ?")
        .bind::<Text, _>(expr)
        .get_result::<Count>(conn)
        .map(|row| row.count)
}
