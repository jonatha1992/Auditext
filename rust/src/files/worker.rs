//! Worker en hilo aparte para cola de archivos: carga modelo una vez, transcribe de a uno y libera al salir.

use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread::{self, JoinHandle};
use std::time::Instant;

use crossbeam_channel::{Receiver, Sender, unbounded};

use crate::history::database_path;

use super::config::discover_whisper_model;
use super::engine::WhisperEngine;
use super::storage::save_file_transcription;
use super::{FileTranscriptionResult, TranscribeOptions};

pub enum FilesCommand {
    TranscribeBatch {
        paths: Vec<PathBuf>,
        options: TranscribeOptions,
    },
    UnloadModel,
    Shutdown,
}

pub enum FilesUpdate {
    ModelLoading,
    ModelReady { load_ms: u64 },
    ModelUnloaded,
    FileStarted { index: usize, total: usize, path: PathBuf },
    Progress { index: usize, total: usize, fraction: f32 },
    FileCompleted {
        index: usize,
        total: usize,
        result: FileTranscriptionResult,
        save_error: Option<String>,
    },
    FileFailed { index: usize, total: usize, path: PathBuf, error: String },
    BatchFinished { completed: usize, cancelled: bool },
}

pub struct FilesWorker {
    cmd_tx: Sender<FilesCommand>,
    upd_rx: Receiver<FilesUpdate>,
    cancel_flag: Arc<AtomicBool>,
    handle: Option<JoinHandle<()>>,
}

impl FilesWorker {
    pub fn spawn(wake: Arc<dyn Fn() + Send + Sync>, save_history: bool) -> Result<Self, String> {
        let (cmd_tx, cmd_rx) = unbounded();
        let (upd_tx, upd_rx) = unbounded();
        let cancel_flag = Arc::new(AtomicBool::new(false));
        let worker_cancel = Arc::clone(&cancel_flag);
        let handle = thread::Builder::new()
            .name("files-whisper".into())
            .spawn(move || worker_loop(cmd_rx, upd_tx, worker_cancel, wake, save_history))
            .map_err(|e| format!("No se pudo iniciar hilo de transcripción: {e}"))?;
        Ok(Self {
            cmd_tx,
            upd_rx,
            cancel_flag,
            handle: Some(handle),
        })
    }

    pub fn start_batch(&self, paths: Vec<PathBuf>, options: TranscribeOptions) {
        self.cancel_flag.store(false, Ordering::Relaxed);
        let _ = self.cmd_tx.send(FilesCommand::TranscribeBatch { paths, options });
    }

    pub fn cancel(&self) {
        self.cancel_flag.store(true, Ordering::Relaxed);
    }

    pub fn unload_model(&self) {
        let _ = self.cmd_tx.send(FilesCommand::UnloadModel);
    }

    pub fn try_recv(&self) -> Option<FilesUpdate> {
        self.upd_rx.try_recv().ok()
    }

    pub fn shutdown(&mut self) {
        self.cancel_flag.store(true, Ordering::Relaxed);
        let _ = self.cmd_tx.send(FilesCommand::Shutdown);
        if let Some(handle) = self.handle.take() {
            let _ = handle.join();
        }
    }
}

impl Drop for FilesWorker {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn emit(tx: &Sender<FilesUpdate>, wake: &Arc<dyn Fn() + Send + Sync>, upd: FilesUpdate) {
    let _ = tx.send(upd);
    wake();
}

fn worker_loop(
    cmd_rx: Receiver<FilesCommand>,
    upd_tx: Sender<FilesUpdate>,
    cancel: Arc<AtomicBool>,
    wake: Arc<dyn Fn() + Send + Sync>,
    save_history: bool,
) {
    let mut engine: Option<WhisperEngine> = None;

    while let Ok(cmd) = cmd_rx.recv() {
        match cmd {
            FilesCommand::Shutdown => break,
            FilesCommand::UnloadModel => {
                if engine.take().is_some() {
                    emit(&upd_tx, &wake, FilesUpdate::ModelUnloaded);
                }
            }
            FilesCommand::TranscribeBatch { paths, options } => {
                if paths.is_empty() {
                    emit(&upd_tx, &wake, FilesUpdate::BatchFinished { completed: 0, cancelled: false });
                    continue;
                }
                if engine.is_none() {
                    emit(&upd_tx, &wake, FilesUpdate::ModelLoading);
                    let t0 = Instant::now();
                    let loaded = discover_whisper_model().and_then(|p| WhisperEngine::load(&p));
                    match loaded {
                        Ok(eng) => {
                            engine = Some(eng);
                            emit(
                                &upd_tx,
                                &wake,
                                FilesUpdate::ModelReady {
                                    load_ms: t0.elapsed().as_millis() as u64,
                                },
                            );
                        }
                        Err(error) => {
                            emit(
                                &upd_tx,
                                &wake,
                                FilesUpdate::FileFailed {
                                    index: 0,
                                    total: paths.len(),
                                    path: paths[0].clone(),
                                    error,
                                },
                            );
                            emit(
                                &upd_tx,
                                &wake,
                                FilesUpdate::BatchFinished {
                                    completed: 0,
                                    cancelled: false,
                                },
                            );
                            continue;
                        }
                    }
                }

                let Some(eng) = engine.as_ref() else {
                    continue;
                };
                let total = paths.len();
                let db_path = database_path();
                let mut completed = 0usize;

                for (index, path) in paths.into_iter().enumerate() {
                    if cancel.load(Ordering::Relaxed) {
                        break;
                    }
                    emit(
                        &upd_tx,
                        &wake,
                        FilesUpdate::FileStarted {
                            index,
                            total,
                            path: path.clone(),
                        },
                    );
                    let p_tx = upd_tx.clone();
                    let p_wake = Arc::clone(&wake);
                    let progress_cb: Arc<dyn Fn(f32) + Send + Sync> = Arc::new(move |fraction| {
                        emit(&p_tx, &p_wake, FilesUpdate::Progress { index, total, fraction });
                    });

                    match eng.transcribe_file(&path, &options, Arc::clone(&cancel), progress_cb) {
                        Ok(result) => {
                            let save_error = save_history
                                .then(|| save_file_transcription(&db_path, &result).err())
                                .flatten();
                            completed += 1;
                            emit(
                                &upd_tx,
                                &wake,
                                FilesUpdate::FileCompleted {
                                    index,
                                    total,
                                    result,
                                    save_error,
                                },
                            );
                        }
                        Err(error) => {
                            if cancel.load(Ordering::Relaxed) {
                                break;
                            }
                            emit(&upd_tx, &wake, FilesUpdate::FileFailed { index, total, path, error });
                        }
                    }
                }

                let cancelled = cancel.load(Ordering::Relaxed);
                emit(&upd_tx, &wake, FilesUpdate::BatchFinished { completed, cancelled });
            }
        }
    }
}
