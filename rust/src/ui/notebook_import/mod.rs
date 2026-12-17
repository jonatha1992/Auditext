//! Diálogo egui para importar cuadernos de NotebookLM al índice local FTS5.

mod view;

use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread::{self, JoinHandle};

use crossbeam_channel::{Receiver, TryRecvError, unbounded};
use eframe::egui;

use crate::notebook_import::cli::NlmClient;
use crate::notebook_import::{
    ImportError, ImportProgress, ImportRequest, IngestResult, NotebookRef, ProfileRef,
    import_notebook,
};

pub(super) const PROFILE_PLACEHOLDER: &str = "Elegí una cuenta…";
pub(super) const NOTEBOOK_PLACEHOLDER: &str = "Elegí un cuaderno…";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum StatusTone {
    Muted,
    Ok,
    Warn,
    Danger,
}

enum WorkerMsg {
    ProfilesLoaded(Result<Vec<ProfileRef>, String>),
    NotebooksLoaded {
        profile: String,
        result: Result<Vec<NotebookRef>, String>,
    },
    Progress(ImportProgress),
    ImportFinished {
        profile: String,
        result: Result<IngestResult, String>,
    },
}

pub struct NotebookImportDialog {
    pub open: bool,
    pub(super) profiles: Vec<ProfileRef>,
    pub(super) selected_profile: Option<usize>,
    pub(super) catalog_profile: Option<String>,
    pub(super) notebooks: Vec<NotebookRef>,
    pub(super) selected_notebook: Option<usize>,
    pub(super) subject_name: String,
    pub(super) refresh: bool,
    pub(super) busy: bool,
    pub(super) stage: String,
    pub(super) progress_current: usize,
    pub(super) progress_total: usize,
    pub(super) status: String,
    pub(super) status_tone: StatusTone,
    pub(super) cancel: Arc<AtomicBool>,
    rx: Option<Receiver<WorkerMsg>>,
    worker: Option<JoinHandle<()>>,
}

impl Default for NotebookImportDialog {
    fn default() -> Self {
        Self {
            open: false,
            profiles: Vec::new(),
            selected_profile: None,
            catalog_profile: None,
            notebooks: Vec::new(),
            selected_notebook: None,
            subject_name: String::new(),
            refresh: false,
            busy: false,
            stage: String::new(),
            progress_current: 0,
            progress_total: 0,
            status: "Elegí una cuenta y un cuaderno de NotebookLM para importar.".into(),
            status_tone: StatusTone::Muted,
            cancel: Arc::new(AtomicBool::new(false)),
            rx: None,
            worker: None,
        }
    }
}

impl NotebookImportDialog {
    pub fn open(&mut self, ctx: &egui::Context) {
        self.open = true;
        if self.profiles.is_empty() && !self.busy {
            self.load_profiles(ctx);
        }
    }

    pub fn drain(&mut self) -> Option<String> {
        let mut msgs: Vec<WorkerMsg> = Vec::new();
        let mut disconnected = false;
        if let Some(rx) = &self.rx {
            loop {
                match rx.try_recv() {
                    Ok(msg) => msgs.push(msg),
                    Err(TryRecvError::Empty) => break,
                    Err(TryRecvError::Disconnected) => {
                        disconnected = true;
                        break;
                    }
                }
            }
        }
        let mut imported_profile = None;
        let mut finished_worker = false;
        for msg in msgs {
            match msg {
                    WorkerMsg::ProfilesLoaded(res) => {
                        self.busy = false;
                        self.stage.clear();
                        finished_worker = true;
                        match res {
                            Ok(list) => {
                                self.profiles = list;
                                self.selected_profile = None;
                                self.catalog_profile = None;
                                self.notebooks.clear();
                                self.selected_notebook = None;
                                self.subject_name.clear();
                                if self.profiles.is_empty() {
                                    self.set_status(
                                        "No hay cuentas conectadas a NotebookLM. Ejecutá `nlm login`.",
                                        StatusTone::Warn,
                                    );
                                } else {
                                    self.set_status("Elegí una cuenta.", StatusTone::Muted);
                                }
                            }
                            Err(err) => self.set_status(err, StatusTone::Danger),
                        }
                    }
                    WorkerMsg::NotebooksLoaded { profile, result } => {
                        self.busy = false;
                        self.stage.clear();
                        finished_worker = true;
                        match result {
                            Ok(list) => {
                                self.catalog_profile = Some(profile);
                                self.notebooks = list;
                                self.selected_notebook = None;
                                self.subject_name.clear();
                                if self.notebooks.is_empty() {
                                    self.set_status(
                                        "La cuenta no tiene cuadernos disponibles.",
                                        StatusTone::Warn,
                                    );
                                } else {
                                    self.set_status("Elegí la materia a importar.", StatusTone::Muted);
                                }
                            }
                            Err(err) => self.set_status(err, StatusTone::Danger),
                        }
                    }
                    WorkerMsg::Progress(p) => {
                        self.stage = p.stage;
                        self.progress_current = p.current;
                        self.progress_total = p.total;
                    }
                    WorkerMsg::ImportFinished { profile, result } => {
                        self.busy = false;
                        self.stage.clear();
                        finished_worker = true;
                        match result {
                            Ok(res) => {
                                let summary = format!(
                                    "Descargadas: {} · Reutilizadas: {} · Con errores: {} · Conservadas: {}\nFuentes disponibles: {} · Pasajes: {}",
                                    res.fetched,
                                    res.reused,
                                    res.failed,
                                    res.retained,
                                    res.available,
                                    res.chunks
                                );
                                let tone = if res.failed > 0 {
                                    StatusTone::Warn
                                } else {
                                    StatusTone::Ok
                                };
                                self.set_status(summary, tone);
                                if res.chunks > 0 {
                                    imported_profile = Some(profile);
                                }
                            }
                            Err(err) => self.set_status(err, StatusTone::Danger),
                        }
                    }
            }
        }
        if disconnected && !finished_worker && self.busy {
            self.busy = false;
            self.stage.clear();
            self.progress_current = 0;
            self.progress_total = 0;
            self.set_status(
                "El trabajador de NotebookLM se interrumpió inesperadamente.",
                StatusTone::Danger,
            );
            finished_worker = true;
        }
        if finished_worker {
            self.rx = None;
            if let Some(handle) = self.worker.take()
                && handle.join().is_err()
                && self.status_tone != StatusTone::Danger
            {
                self.set_status(
                    "El trabajador de NotebookLM finalizó con error.",
                    StatusTone::Danger,
                );
            }
        }
        imported_profile
    }

    pub fn shutdown(&mut self) {
        self.cancel.store(true, Ordering::Relaxed);
        self.rx = None;
        self.busy = false;
        if let Some(handle) = self.worker.take()
            && handle.join().is_err()
            && self.status_tone != StatusTone::Danger
        {
            self.set_status(
                "El trabajador de NotebookLM finalizó con error.",
                StatusTone::Danger,
            );
        }
    }

    pub(super) fn close(&mut self) {
        self.shutdown();
        self.open = false;
    }

    pub(super) fn select_notebook(&mut self, idx: usize) {
        if let Some(nb) = self.notebooks.get(idx) {
            self.selected_notebook = Some(idx);
            self.subject_name.clone_from(&nb.title);
            self.set_status("Listo para importar al índice local.", StatusTone::Muted);
        }
    }

    pub(super) fn set_status(&mut self, text: impl Into<String>, tone: StatusTone) {
        self.status = text.into();
        self.status_tone = tone;
    }

    fn spawn_job(&mut self, stage: &str, job: impl FnOnce(crossbeam_channel::Sender<WorkerMsg>, Arc<AtomicBool>) + Send + 'static) {
        self.shutdown();
        let (tx, rx) = unbounded();
        let cancel = Arc::new(AtomicBool::new(false));
        self.cancel = Arc::clone(&cancel);
        self.rx = Some(rx);
        self.busy = true;
        self.stage = stage.to_string();
        self.progress_current = 0;
        self.progress_total = 0;
        self.worker = Some(thread::spawn(move || job(tx, cancel)));
    }

    pub(super) fn load_profiles(&mut self, ctx: &egui::Context) {
        let wake = ctx.clone();
        self.set_status("Buscando cuentas de NotebookLM…", StatusTone::Muted);
        self.spawn_job("Buscando cuentas…", move |tx, cancel| {
            let res = NlmClient::discover()
                .and_then(|c| c.list_profiles(&cancel))
                .map_err(|e| e.to_string());
            let _ = tx.send(WorkerMsg::ProfilesLoaded(res));
            wake.request_repaint();
        });
    }

    pub(super) fn load_notebooks(&mut self, ctx: &egui::Context, profile: String) {
        let wake = ctx.clone();
        self.catalog_profile = None;
        self.notebooks.clear();
        self.selected_notebook = None;
        self.subject_name.clear();
        self.set_status("Consultando cuadernos de NotebookLM…", StatusTone::Muted);
        self.spawn_job("Consultando cuadernos…", move |tx, cancel| {
            let res = NlmClient::discover()
                .and_then(|c| c.list_notebooks(Some(&profile), &cancel))
                .map_err(|e| e.to_string());
            let _ = tx.send(WorkerMsg::NotebooksLoaded { profile, result: res });
            wake.request_repaint();
        });
    }

    pub(super) fn start_import(&mut self, ctx: &egui::Context) {
        let Some(profile) = self.catalog_profile.clone() else { return; };
        let Some(nb) = self.selected_notebook.and_then(|i| self.notebooks.get(i)).cloned() else { return; };
        let title = self.subject_name.trim().to_string();
        if title.is_empty() {
            return;
        }
        let refresh = self.refresh;
        let wake = ctx.clone();
        self.set_status("Importando fuentes al índice local…", StatusTone::Muted);
        self.spawn_job("Iniciando importación…", move |tx, cancel| {
            let res = NlmClient::discover().and_then(|client| {
                let mut on_progress = |p: ImportProgress| {
                    let _ = tx.send(WorkerMsg::Progress(p));
                    wake.request_repaint();
                };
                let req = ImportRequest {
                    profile: &profile,
                    notebook_id: &nb.id,
                    title: &title,
                    refresh,
                    root: None,
                };
                import_notebook(&client, &req, &cancel, &mut on_progress)
            });
            let mapped = res.map_err(|err| match err {
                ImportError::Cancelled => "Importación cancelada por el usuario.".into(),
                other => other.to_string(),
            });
            let _ = tx.send(WorkerMsg::ImportFinished { profile, result: mapped });
            wake.request_repaint();
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn selecting_notebook_populates_subject_name() {
        let mut dlg = NotebookImportDialog::default();
        dlg.notebooks.push(NotebookRef {
            id: "03801fa9-e1e9-4d82-9737-8bf7f6f4f23f".into(),
            title: "Inteligencia Artificial".into(),
            source_count: 10,
        });
        dlg.select_notebook(0);
        assert_eq!(dlg.selected_notebook, Some(0));
        assert_eq!(dlg.subject_name, "Inteligencia Artificial");
    }

    #[test]
    fn dead_worker_channel_resets_busy_and_shows_error() {
        let mut dlg = NotebookImportDialog::default();
        let (tx, rx) = unbounded::<WorkerMsg>();
        dlg.rx = Some(rx);
        dlg.busy = true;
        dlg.stage = "Importando".into();
        drop(tx);

        assert!(dlg.drain().is_none());
        assert!(!dlg.busy);
        assert!(dlg.stage.is_empty());
        assert_eq!(dlg.status_tone, StatusTone::Danger);
        assert!(dlg.status.contains("interrumpió"));
        assert!(dlg.rx.is_none());
    }

    #[test]
    fn close_cancels_worker_and_resets_state() {
        let mut dlg = NotebookImportDialog {
            open: true,
            busy: true,
            cancel: Arc::new(AtomicBool::new(false)),
            ..Default::default()
        };
        let cancel = Arc::clone(&dlg.cancel);

        dlg.close();

        assert!(!dlg.open);
        assert!(!dlg.busy);
        assert!(cancel.load(Ordering::Relaxed));
        assert!(dlg.rx.is_none());
    }
}
