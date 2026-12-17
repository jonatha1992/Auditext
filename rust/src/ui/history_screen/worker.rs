//! Hilo dedicado para consultas SQLite, borrado y exportación sin bloquear la UI.

use std::path::PathBuf;
use std::sync::Arc;
use std::thread::{self, JoinHandle};

use crossbeam_channel::{Receiver, Sender, unbounded};

use crate::export::{ExportFormat, export_text, save_file_dialog};

use super::store::{HistoryDetail, HistoryPage, delete_record, fetch_detail, query_page};

pub enum HistoryCommand {
    LoadPage {
        request_id: u64,
        query: String,
        page: usize,
        auto_select_first: bool,
    },
    LoadDetail {
        request_id: u64,
        id: i64,
    },
    Delete {
        request_id: u64,
        id: i64,
        file_path: String,
        reload_query: String,
        reload_page: usize,
    },
    ExportWithDialog {
        format: ExportFormat,
        heading: String,
        default_name: String,
        text: String,
    },
}

pub enum HistoryUpdate {
    PageLoaded {
        request_id: u64,
        page: HistoryPage,
        auto_detail: Option<HistoryDetail>,
    },
    DetailLoaded {
        request_id: u64,
        detail: Option<HistoryDetail>,
    },
    Deleted {
        request_id: u64,
        deleted_id: i64,
        page: HistoryPage,
        auto_detail: Option<HistoryDetail>,
    },
    ExportFinished {
        message: String,
        is_error: bool,
    },
    Error {
        request_id: u64,
        message: String,
    },
}

pub struct HistoryWorker {
    tx: Option<Sender<HistoryCommand>>,
    rx: Receiver<HistoryUpdate>,
    handle: Option<JoinHandle<()>>,
}

impl HistoryWorker {
    pub fn spawn(db_path: PathBuf, wake: Arc<dyn Fn() + Send + Sync>) -> Result<Self, String> {
        let (cmd_tx, cmd_rx) = unbounded::<HistoryCommand>();
        let (upd_tx, upd_rx) = unbounded::<HistoryUpdate>();
        let handle = thread::Builder::new()
            .name("history-worker".into())
            .spawn(move || run_worker(db_path, cmd_rx, upd_tx, wake))
            .map_err(|err| format!("No se pudo iniciar el hilo de historial: {err}"))?;
        Ok(Self {
            tx: Some(cmd_tx),
            rx: upd_rx,
            handle: Some(handle),
        })
    }

    pub fn send(&self, cmd: HistoryCommand) -> bool {
        self.tx.as_ref().is_some_and(|tx| tx.send(cmd).is_ok())
    }

    pub fn try_recv(&self) -> Option<HistoryUpdate> {
        self.rx.try_recv().ok()
    }
}

impl Drop for HistoryWorker {
    fn drop(&mut self) {
        drop(self.tx.take());
        if let Some(handle) = self.handle.take() {
            let _ = handle.join();
        }
    }
}

fn run_worker(
    db_path: PathBuf,
    rx: Receiver<HistoryCommand>,
    tx: Sender<HistoryUpdate>,
    wake: Arc<dyn Fn() + Send + Sync>,
) {
    for cmd in rx {
        let update = match cmd {
            HistoryCommand::LoadPage {
                request_id,
                query,
                page,
                auto_select_first,
            } => match query_page(&db_path, &query, page) {
                Ok(page_data) => {
                    let auto_detail = if auto_select_first {
                        page_data
                            .items
                            .first()
                            .and_then(|first| fetch_detail(&db_path, first.id).ok().flatten())
                    } else {
                        None
                    };
                    HistoryUpdate::PageLoaded {
                        request_id,
                        page: page_data,
                        auto_detail,
                    }
                }
                Err(message) => HistoryUpdate::Error {
                    request_id,
                    message,
                },
            },
            HistoryCommand::LoadDetail { request_id, id } => match fetch_detail(&db_path, id) {
                Ok(detail) => HistoryUpdate::DetailLoaded { request_id, detail },
                Err(message) => HistoryUpdate::Error {
                    request_id,
                    message,
                },
            },
            HistoryCommand::Delete {
                request_id,
                id,
                file_path,
                reload_query,
                reload_page,
            } => match delete_record(&db_path, id, &file_path) {
                Ok(_) => match query_page(&db_path, &reload_query, reload_page) {
                    Ok(page_data) => {
                        let auto_detail = page_data
                            .items
                            .first()
                            .and_then(|first| fetch_detail(&db_path, first.id).ok().flatten());
                        HistoryUpdate::Deleted {
                            request_id,
                            deleted_id: id,
                            page: page_data,
                            auto_detail,
                        }
                    }
                    Err(message) => HistoryUpdate::Error {
                        request_id,
                        message,
                    },
                },
                Err(message) => HistoryUpdate::Error {
                    request_id,
                    message,
                },
            },
            HistoryCommand::ExportWithDialog {
                format,
                heading,
                default_name,
                text,
            } => match save_file_dialog(&default_name, format) {
                None => continue,
                Some(dest) => match export_text(format, &heading, &text, &dest) {
                    Ok(outcome) => {
                        let note = if outcome.used_plain_fallback {
                            " (sin marcas de tiempo; guardado como texto plano)"
                        } else {
                            ""
                        };
                        HistoryUpdate::ExportFinished {
                            message: format!("Exportado {} en {}{note}", format.label(), dest.display()),
                            is_error: false,
                        }
                    }
                    Err(err) => HistoryUpdate::ExportFinished {
                        message: format!("No se pudo exportar {}: {err}", format.label()),
                        is_error: true,
                    },
                },
            },
        };
        if tx.send(update).is_err() {
            break;
        }
        wake();
    }
}
