pub mod fts;
pub mod models;
pub mod schema;

use std::path::Path;
use std::time::Duration;

use diesel::Connection;
use diesel::SqliteConnection;
use diesel::connection::SimpleConnection;
use diesel::result::{ConnectionError, DatabaseErrorKind, QueryResult};

const SCHEMA: &str = "
CREATE TABLE IF NOT EXISTS transcripciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT UNIQUE,
    file_name TEXT,
    duration TEXT,
    transcription TEXT,
    summary TEXT,
    language TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
";

fn connection_error(err: ConnectionError) -> diesel::result::Error {
    diesel::result::Error::DatabaseError(
        DatabaseErrorKind::UnableToSendCommand,
        Box::new(err.to_string()),
    )
}

pub fn connect(path: &Path) -> QueryResult<SqliteConnection> {
    let mut conn =
        SqliteConnection::establish(&path.to_string_lossy()).map_err(connection_error)?;
    conn.set_busy_timeout(Duration::from_secs(2));
    Ok(conn)
}

pub fn open(path: &Path) -> QueryResult<SqliteConnection> {
    let mut conn = connect(path)?;
    conn.batch_execute(SCHEMA)?;
    Ok(conn)
}

pub fn open_read_only(path: &Path) -> QueryResult<SqliteConnection> {
    let file = path.to_string_lossy().replace('\\', "/");
    let mut conn =
        SqliteConnection::establish(&format!("file:{file}?mode=ro")).map_err(connection_error)?;
    conn.set_busy_timeout(Duration::from_millis(100));
    Ok(conn)
}
