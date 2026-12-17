//! Estado y coordinación de la pantalla Archivos (cola, worker Whisper, exportación).

mod controls;
pub(super) mod dialog;
pub mod view;

use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant};

use eframe::egui;

use crate::export::{ExportFormat, TRANSCRIPT_HEADING, export_text, save_file_dialog, suggested_filename};
use crate::files::decode::{is_supported_audio, probe_duration_secs};
use crate::files::worker::{FilesUpdate, FilesWorker};
use crate::files::{TranscribeOptions, format_time};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum QueueItemStatus {
    Pending,
    Processing,
    Done,
    Failed,
}

impl QueueItemStatus {
    pub const fn label(self) -> &'static str {
        match self {
            Self::Pending => "Pendiente",
            Self::Processing => "Procesando",
            Self::Done => "Listo",
            Self::Failed => "Error",
        }
    }
}

#[derive(Debug, Clone)]
pub struct QueueItem {
    pub path: PathBuf,
    pub file_name: String,
    pub duration_label: String,
    pub status: QueueItemStatus,
    pub selected: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InputLanguage {
    Spanish,
    English,
    Auto,
}

impl InputLanguage {
    pub const ALL: [Self; 3] = [Self::Spanish, Self::English, Self::Auto];

    pub const fn label(self) -> &'static str {
        match self {
            Self::Spanish => "Español",
            Self::English => "Inglés",
            Self::Auto => "Detectar automáticamente",
        }
    }

    pub fn code(self) -> Option<String> {
        match self {
            Self::Spanish => Some("es".to_owned()),
            Self::English => Some("en".to_owned()),
            Self::Auto => None,
        }
    }
}

pub struct FilesScreenState {
    pub queue: Vec<QueueItem>,
    pub transcript: String,
    pub last_file_name: String,
    pub language: InputLanguage,
    pub timestamps: bool,
    pub use_vad: bool,
    pub running: bool,
    pub model_loading: bool,
    pub model_loaded: bool,
    pub progress: f32,
    pub progress_label: String,
    pub status_banner: Option<(String, bool)>,
    pub copied_until: Option<Instant>,
    worker: Option<FilesWorker>,
    active_indices: Vec<usize>,
}

impl Default for FilesScreenState {
    fn default() -> Self {
        Self::new()
    }
}

impl FilesScreenState {
    pub fn new() -> Self {
        Self {
            queue: Vec::new(),
            transcript: String::new(),
            last_file_name: String::new(),
            language: InputLanguage::Spanish,
            timestamps: true,
            use_vad: true,
            running: false,
            model_loading: false,
            model_loaded: false,
            progress: 0.0,
            progress_label: String::new(),
            status_banner: None,
            copied_until: None,
            worker: None,
            active_indices: Vec::new(),
        }
    }

    pub fn ensure_worker(&mut self, ctx: &egui::Context) {
        if self.worker.is_some() {
            return;
        }
        let wake_ctx = ctx.clone();
        let wake: Arc<dyn Fn() + Send + Sync> = Arc::new(move || wake_ctx.request_repaint());
        match FilesWorker::spawn(wake, true) {
            Ok(w) => self.worker = Some(w),
            Err(err) => self.status_banner = Some((err, true)),
        }
    }

    pub fn pick_files(&mut self) {
        let paths = dialog::open_audio_files_dialog();
        if !paths.is_empty() {
            self.add_paths(paths);
        }
    }

    pub fn add_paths(&mut self, paths: Vec<PathBuf>) {
        let mut added = 0usize;
        let mut skipped = 0usize;
        for path in paths {
            if !is_supported_audio(&path) {
                skipped += 1;
                continue;
            }
            if self.queue.iter().any(|item| item.path == path) {
                continue;
            }
            let file_name = path
                .file_name()
                .and_then(|n| n.to_str())
                .unwrap_or("audio")
                .to_owned();
            let duration_label = probe_duration_secs(&path)
                .map(format_time)
                .unwrap_or_else(|| "--:--".to_owned());
            self.queue.push(QueueItem {
                path,
                file_name,
                duration_label,
                status: QueueItemStatus::Pending,
                selected: true,
            });
            added += 1;
        }
        if added > 0 {
            self.status_banner = Some((format!("Se agregaron {added} archivo(s) a la cola."), false));
        } else if skipped > 0 {
            self.status_banner = Some((
                "Formato no soportado. Usá MP3, WAV, M4A, FLAC o AAC.".to_owned(),
                true,
            ));
        }
    }

    pub fn remove_selected(&mut self) {
        if self.running {
            return;
        }
        self.queue.retain(|item| !item.selected);
    }

    pub fn clear_queue(&mut self) {
        if self.running {
            return;
        }
        self.queue.clear();
    }

    pub fn start_transcription(&mut self, ctx: &egui::Context) {
        if self.running {
            return;
        }
        let mut indices: Vec<usize> = self
            .queue
            .iter()
            .enumerate()
            .filter(|(_, item)| item.selected)
            .map(|(idx, _)| idx)
            .collect();
        if indices.is_empty() && !self.queue.is_empty() {
            indices = (0..self.queue.len()).collect();
        }
        if indices.is_empty() {
            self.status_banner = Some((
                "Agregá al menos un archivo de audio antes de transcribir.".to_owned(),
                true,
            ));
            return;
        }
        self.ensure_worker(ctx);
        let Some(worker) = &self.worker else {
            return;
        };
        let paths: Vec<PathBuf> = indices
            .iter()
            .map(|&idx| {
                self.queue[idx].status = QueueItemStatus::Pending;
                self.queue[idx].path.clone()
            })
            .collect();
        let options = TranscribeOptions {
            language: self.language.code(),
            timestamps: self.timestamps,
            use_vad: self.use_vad,
            ..TranscribeOptions::default()
        };
        self.active_indices = indices;
        self.running = true;
        self.transcript.clear();
        self.last_file_name.clear();
        self.progress = 0.0;
        self.progress_label = format!("Iniciando lote de {} archivo(s)...", paths.len());
        self.status_banner = None;
        worker.start_batch(paths, options);
    }

    pub fn cancel_transcription(&mut self) {
        if !self.running {
            return;
        }
        if let Some(worker) = &self.worker {
            worker.cancel();
        }
        self.progress_label = "Cancelando...".to_owned();
    }

    pub fn export_current(&mut self, format: ExportFormat) {
        let text = self.transcript.trim();
        if text.is_empty() {
            self.status_banner = Some(("No hay texto transcripto para exportar.".to_owned(), true));
            return;
        }
        let base_name = if self.last_file_name.is_empty() {
            "transcripcion"
        } else {
            &self.last_file_name
        };
        let default_name = suggested_filename(base_name, format);
        let Some(path) = save_file_dialog(&default_name, format) else {
            return;
        };
        match export_text(format, TRANSCRIPT_HEADING, text, &path) {
            Ok(outcome) => {
                let note = if outcome.used_plain_fallback {
                    " (sin marcas de tiempo, guardado como texto plano)"
                } else {
                    ""
                };
                self.status_banner = Some((
                    format!("Exportado en {}{note}", path.display()),
                    false,
                ));
            }
            Err(err) => {
                self.status_banner = Some((format!("Error al exportar: {err}"), true));
            }
        }
    }

    pub fn copy_transcript(&mut self, ctx: &egui::Context) {
        let text = self.transcript.trim();
        if text.is_empty() {
            return;
        }
        ctx.copy_text(text.to_owned());
        self.copied_until = Some(Instant::now() + Duration::from_secs(2));
    }

    pub fn drain_updates(&mut self) -> bool {
        let Some(worker) = &self.worker else {
            return false;
        };
        let mut updates = Vec::new();
        while let Some(upd) = worker.try_recv() {
            updates.push(upd);
        }
        let mut batch_finished = false;
        for upd in updates {
            match upd {
                FilesUpdate::ModelLoading => {
                    self.model_loading = true;
                    self.progress_label = "Cargando modelo Whisper...".to_owned();
                }
                FilesUpdate::ModelReady { load_ms } => {
                    self.model_loading = false;
                    self.model_loaded = true;
                    self.progress_label = format!("Modelo listo ({load_ms} ms)");
                }
                FilesUpdate::ModelUnloaded => {
                    self.model_loaded = false;
                }
                FilesUpdate::FileStarted { index, total, path } => {
                    if let Some(&q_idx) = self.active_indices.get(index)
                        && let Some(item) = self.queue.get_mut(q_idx)
                    {
                        item.status = QueueItemStatus::Processing;
                    }
                    let name = path
                        .file_name()
                        .and_then(|n| n.to_str())
                        .unwrap_or("audio");
                    self.progress = index as f32 / total.max(1) as f32;
                    self.progress_label = format!("Procesando {}/{}: {name}", index + 1, total);
                }
                FilesUpdate::Progress { index, total, fraction } => {
                    let overall = (index as f32 + fraction.clamp(0.0, 1.0)) / total.max(1) as f32;
                    self.progress = overall.clamp(0.0, 1.0);
                    let pct = (fraction.clamp(0.0, 1.0) * 100.0).round() as u32;
                    self.progress_label = format!("Transcribiendo {pct}% ({}/{})", index + 1, total);
                }
                FilesUpdate::FileCompleted { index, total, result, save_error } => {
                    if let Some(&q_idx) = self.active_indices.get(index)
                        && let Some(item) = self.queue.get_mut(q_idx)
                    {
                        item.status = QueueItemStatus::Done;
                    }
                    self.last_file_name = result.file_name.clone();
                    if !self.transcript.is_empty() {
                        self.transcript.push_str("\n\n");
                    }
                    self.transcript.push_str(&result.formatted_text);
                    self.progress = (index + 1) as f32 / total.max(1) as f32;
                    if let Some(err) = save_error {
                        self.status_banner = Some((format!("Transcripto, pero no se guardó en historial: {err}"), true));
                    }
                }
                FilesUpdate::FileFailed { index, total, path, error } => {
                    self.progress = (index + 1) as f32 / total.max(1) as f32;
                    if let Some(&q_idx) = self.active_indices.get(index)
                        && let Some(item) = self.queue.get_mut(q_idx)
                    {
                        item.status = QueueItemStatus::Failed;
                    }
                    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("audio");
                    self.status_banner = Some((format!("{name}: {error}"), true));
                }
                FilesUpdate::BatchFinished { completed, cancelled } => {
                    self.running = false;
                    self.model_loading = false;
                    self.progress = if cancelled { 0.0 } else { 1.0 };
                    self.progress_label.clear();
                    batch_finished = true;
                    for idx in self.active_indices.drain(..) {
                        if self.queue[idx].status == QueueItemStatus::Processing {
                            self.queue[idx].status = QueueItemStatus::Pending;
                        }
                    }
                    if cancelled {
                        self.status_banner = Some(("Transcripción cancelada.".to_owned(), false));
                    } else if completed > 0 && self.status_banner.is_none() {
                        self.status_banner = Some((
                            format!("Transcripción completa ({completed} archivo(s)) y guardada en historial."),
                            false,
                        ));
                    }
                }
            }
        }
        batch_finished
    }

    /// Libera el modelo Whisper al salir de la pantalla si no hay cola ejecutándose.
    pub fn on_leave(&mut self) {
        if !self.running && self.model_loaded && let Some(worker) = &self.worker {
            worker.unload_model();
        }
    }

    pub fn shutdown(&mut self) {
        if let Some(worker) = &mut self.worker {
            worker.shutdown();
        }
    }
}
