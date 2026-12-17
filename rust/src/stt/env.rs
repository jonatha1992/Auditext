//! Descubrimiento de `.env` y construcción del runtime async para el coach.

use std::path::PathBuf;

pub(crate) fn find_dotenv_path() -> Option<PathBuf> {
    let path = crate::paths::data_home().ok()?.join(".env");
    path.is_file().then_some(path)
}

pub(crate) fn build_coach_runtime() -> Result<tokio::runtime::Runtime, String> {
    tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .thread_name("resolver-coach-rt")
        .enable_all()
        .build()
        .map_err(|e| format!("No se pudo iniciar runtime async: {e}"))
}
