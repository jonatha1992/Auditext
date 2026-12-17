mod dialog;
mod view;

use std::path::PathBuf;
use std::sync::Arc;

use crossbeam_channel::{Receiver, bounded};
use eframe::egui;

use crate::diligence::{Event, Header, Outcome, Turn, load_paths, report, scan_folder};
use crate::diligence::rules::{DEFAULT_MODEL, Proposal, Suggestion, ollama_client, rules};
use crate::files::{TranscribeOptions, worker::{FilesUpdate, FilesWorker}};
use super::tokens::Palette;

#[derive(Default)]
pub struct DiligenceScreen {
    header: Header,
    keywords: String,
    model: String,
    language: Option<String>,
    initialized: bool,
    events: Vec<Event>,
    suggestions: Vec<Option<Suggestion>>,
    selected: usize,
    status: String,
    job: Option<Receiver<Result<Update, String>>>,
    whisper: Option<FilesWorker>,
    batch: Vec<usize>,
    failed: usize,
    auto_start: bool,
}

enum Update {
    Loaded(Vec<Event>, String),
    Suggested(Vec<(usize, Suggestion)>, String),
    Exported(PathBuf),
    Unchanged,
}

impl DiligenceScreen {
    pub fn queue(&mut self, ctx: &egui::Context, paths: Vec<PathBuf>) {
        self.auto_start = true;
        self.load(ctx, paths);
    }

    pub fn on_leave(&mut self) {
        if let Some(worker) = &self.whisper {
            worker.unload_model();
        }
    }

    pub fn shutdown(&mut self) {
        if let Some(mut worker) = self.whisper.take() {
            worker.shutdown();
        }
    }

    pub fn render(&mut self, ctx: &egui::Context, palette: Palette) {
        if !self.initialized {
            self.language = Some("es".into());
            self.model = DEFAULT_MODEL.into();
            self.initialized = true;
        }
        view::render(ctx, palette, self);
    }

    pub fn drain(&mut self, ctx: &egui::Context) -> bool {
        if let Some(job) = &self.job {
            let result = match job.try_recv() {
                Ok(result) => Some(result),
                Err(crossbeam_channel::TryRecvError::Disconnected) => Some(Err("Se interrumpió la operación.".into())),
                Err(crossbeam_channel::TryRecvError::Empty) => None,
            };
            if let Some(result) = result {
                self.job = None;
                match result {
                    Ok(Update::Loaded(events, source)) => {
                        self.suggestions = (0..events.len()).map(|_| None).collect();
                        self.events = events;
                        self.selected = 0;
                        self.status = format!("{} audios B-* · {source}", self.events.len());
                        if std::mem::take(&mut self.auto_start) {
                            self.events.iter_mut().for_each(|event| event.outcome = Outcome::Transcribe);
                            self.start(ctx);
                        }
                    }
                    Ok(Update::Suggested(suggestions, status)) => {
                        for (index, suggestion) in suggestions { self.suggestions[index] = Some(suggestion); }
                        self.status = status;
                    }
                    Ok(Update::Exported(path)) => self.status = format!("Informe guardado en {}", path.display()),
                    Ok(Update::Unchanged) => self.status.clear(),
                    Err(err) => { self.auto_start = false; self.status = err; }
                }
            }
        }
        while let Some(update) = self.whisper.as_ref().and_then(FilesWorker::try_recv) {
            match update {
                FilesUpdate::ModelLoading => self.status = "Cargando modelo Whisper…".into(),
                FilesUpdate::Progress { index, total, fraction } => self.status = format!("Transcribiendo {}/{total}: {:.0} %", index + 1, fraction * 100.0),
                FilesUpdate::FileCompleted { index, result, .. } => {
                    let index = self.batch[index];
                    let event = &mut self.events[index];
                    if event.duration == 0.0 { event.duration = result.duration_secs; }
                    event.turns = result.segments.into_iter().map(|segment| Turn { segment, speaker_b: false }).collect();
                    event.transcript = result.plain_text;
                    self.suggestions[index] = None;
                }
                FilesUpdate::FileFailed { path, error, .. } => {
                    self.failed += 1;
                    let msg = format!("{}: {error}", path.display());
                    self.status = msg.clone();
                    eprintln!("[diligencia] {msg}");
                }
                FilesUpdate::BatchFinished { completed, cancelled } => {
                    self.whisper = None;
                    let state = if cancelled { "Transcripción cancelada" } else { "Transcripción terminada" };
                    let detail = if completed == 0 && self.failed > 0 { format!(" · {}", self.status) } else { String::new() };
                    self.status = format!("{state}: {completed} audios, {} con error{detail}", self.failed);
                    return completed > 0;
                }
                _ => {}
            }
        }
        false
    }

    fn busy(&self) -> bool { self.job.is_some() || self.whisper.is_some() }

    fn launch(&mut self, ctx: &egui::Context, label: &str, job: impl FnOnce() -> Result<Update, String> + Send + 'static) {
        let (tx, rx) = bounded(1);
        let wake = ctx.clone();
        match std::thread::Builder::new().name("diligencia".into()).spawn(move || {
            if tx.send(job()).is_ok() { wake.request_repaint(); }
        }) {
            Ok(_) => { self.job = Some(rx); self.status = label.into(); }
            Err(err) => self.status = format!("No se pudo iniciar la operación: {err}"),
        }
    }

    fn load(&mut self, ctx: &egui::Context, paths: Vec<PathBuf>) {
        self.launch(ctx, "Buscando audios…", move || {
            load_paths(paths).map(|events| Update::Loaded(events, "Archivos seleccionados".into()))
                .map_err(|err| format!("No se pudieron leer los audios: {err}"))
        });
    }

    fn folder(&mut self, ctx: &egui::Context) {
        self.launch(ctx, "Seleccionando carpeta…", || {
            let Some(path) = dialog::pick_folder()? else { return Ok(Update::Unchanged); };
            scan_folder(&path).map(|events| Update::Loaded(events, path.display().to_string()))
                .map_err(|err| format!("No se pudo leer la carpeta: {err}"))
        });
    }

    fn files(&mut self, ctx: &egui::Context) {
        self.launch(ctx, "Seleccionando audios…", || {
            let paths = super::files::dialog::open_audio_files_dialog();
            if paths.is_empty() { return Ok(Update::Unchanged); }
            load_paths(paths).map(|events| Update::Loaded(events, "Archivos seleccionados".into()))
                .map_err(|err| format!("No se pudieron leer los audios: {err}"))
        });
    }

    fn export_dialog(&mut self, ctx: &egui::Context) {
        let header = self.header.clone();
        let events = self.events.clone();
        let default_name = if header.produced.trim().is_empty() {
            "diligencia.docx".to_owned()
        } else {
            format!("diligencia_{}.docx", header.produced.trim())
        };
        self.launch(ctx, "Generando informe…", move || {
            let Some(path) = crate::export::save_file_dialog(&default_name, crate::export::ExportFormat::Docx) else {
                return Ok(Update::Unchanged);
            };
            report::export(&path, &header, &events).map_err(|err| format!("No se pudo guardar el informe: {err}"))?;
            Ok(Update::Exported(path))
        });
    }

    fn start(&mut self, ctx: &egui::Context) {
        let (batch, paths): (Vec<_>, Vec<_>) = self.events.iter().enumerate().filter(|(_, event)| event.outcome == Outcome::Transcribe)
            .map(|(index, event)| (index, event.path.clone())).unzip();
        if paths.is_empty() { return; }
        let wake = ctx.clone();
        match FilesWorker::spawn(Arc::new(move || wake.request_repaint()), false) {
            Ok(worker) => {
                self.selected = batch[0];
                self.batch = batch;
                self.failed = 0;
                worker.start_batch(paths, TranscribeOptions { language: self.language.clone(), ..Default::default() });
                self.whisper = Some(worker);
                self.status = "Preparando transcripción…".into();
            }
            Err(err) => self.status = err,
        }
    }

    fn suggest(&mut self, ctx: &egui::Context) {
        let items: Vec<_> = self.events.iter().enumerate().map(|(index, event)| (index, event.analysis_text(), event.duration))
            .filter(|(_, text, _)| !text.trim().is_empty()).collect();
        if items.is_empty() { self.status = "No hay transcripciones para analizar.".into(); return; }
        let model = match self.model.trim() {
            "" => DEFAULT_MODEL.to_owned(),
            value => value.to_owned(),
        };
        let keywords = self.keywords.clone();
        self.launch(ctx, "Analizando transcripciones…", move || {
            let mut results = Vec::with_capacity(items.len());
            let mut local = match (ollama_client(), tokio::runtime::Builder::new_current_thread().enable_all().build()) {
                (Ok(client), Ok(runtime)) => Some((client, runtime)),
                (Err(err), _) => return Err(format!("No se pudo iniciar el cliente Ollama: {err}")),
                (_, Err(err)) => return Err(format!("No se pudo iniciar el análisis: {err}")),
            };
            let mut unavailable = None;
            let mut successes = 0;
            for (index, text, duration) in items {
                let mut suggestion = rules(&text, duration, &keywords);
                if suggestion.proposal != Proposal::Negative && let Some((client, runtime)) = &local {
                    match runtime.block_on(suggestion.with_ollama(client, &text, duration, &model)) {
                        Ok(()) => successes += 1,
                        Err(err) => { unavailable = Some(err); local = None; }
                    }
                }
                results.push((index, suggestion));
            }
            let status = if let Some(err) = unavailable { format!("{err} Se usaron reglas en los audios sin análisis local.") }
                else if successes > 0 { format!("Sugerencias listas; {successes} con Ollama.") }
                else { "Sugerencias listas: sólo reglas.".into() };
            Ok(Update::Suggested(results, status))
        });
    }
}
