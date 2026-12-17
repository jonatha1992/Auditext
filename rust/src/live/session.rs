//! Sesión de transcripción en vivo: reutiliza captura loopback y Vosk STT.

use std::io::Write;
use std::path::PathBuf;
use std::sync::Arc;
use std::thread;

use crossbeam_channel::{Receiver, Sender, bounded, select, unbounded};

use crate::audio::loopback::{AudioControl, Capture};
use crate::audio::sources::{AudioPicker, Source, discover};
use crate::stt::config::discover_stt_config;
use crate::stt::process::{SttEvent, SttProcess};
use crate::stt::synthetic_pcm::spawn_synthetic_pcm_once_and_close;

const PCM_CHANNEL_CAPACITY: usize = 32;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum LiveStatus {
    #[default]
    Idle,
    Starting,
    Listening,
    Paused,
    Stopped,
    Unavailable,
}

impl LiveStatus {
    pub fn label(self) -> &'static str {
        match self {
            Self::Idle => "Inactivo",
            Self::Starting => "Iniciando audio…",
            Self::Listening => "Escuchando",
            Self::Paused => "En pausa",
            Self::Stopped => "Detenido",
            Self::Unavailable => "Sin motor de voz",
        }
    }

    pub fn is_active(self) -> bool {
        matches!(self, Self::Starting | Self::Listening | Self::Paused)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LiveEvent {
    StatusChanged(LiveStatus),
    Partial(String),
    Final(String),
    Notice {
        status: Option<LiveStatus>,
        detail: String,
    },
    AudioEnded,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LiveCommand {
    TogglePause,
    Stop,
    RefreshAudioSources,
    SelectAudioSource(Source),
}

#[derive(Debug, Clone)]
pub enum LiveAudioInput {
    Loopback(AudioPicker),
    SyntheticPcm {
        path: PathBuf,
        duration_secs: Option<u64>,
    },
}

pub struct LiveSessionHandle {
    cmd_tx: Sender<LiveCommand>,
    event_rx: Receiver<LiveEvent>,
}

impl LiveSessionHandle {
    pub fn send(&self, cmd: LiveCommand) -> bool {
        self.cmd_tx.send(cmd).is_ok()
    }

    pub fn try_recv(&self) -> Result<LiveEvent, crossbeam_channel::TryRecvError> {
        self.event_rx.try_recv()
    }
}

#[cfg(test)]
pub fn test_handle() -> (Sender<LiveEvent>, LiveSessionHandle, Receiver<LiveCommand>) {
    let (event_tx, event_rx) = unbounded();
    let (cmd_tx, cmd_rx) = unbounded();
    (event_tx, LiveSessionHandle { cmd_tx, event_rx }, cmd_rx)
}

impl Drop for LiveSessionHandle {
    fn drop(&mut self) {
        let _ = self.cmd_tx.send(LiveCommand::Stop);
    }
}

pub fn spawn_live_transcription<F>(input: LiveAudioInput, wake_ui: F) -> LiveSessionHandle
where
    F: Fn() + Send + Sync + 'static,
{
    let (event_tx, event_rx) = unbounded();
    let (cmd_tx, cmd_rx) = unbounded();
    let wake: Arc<dyn Fn() + Send + Sync> = Arc::new(wake_ui);
    thread::Builder::new()
        .name("envivo-session".into())
        .spawn(move || {
            run_live_transcription(input, &event_tx, &cmd_rx, &wake);
        })
        .expect("no se pudo crear el hilo de transcripción en vivo");
    LiveSessionHandle { cmd_tx, event_rx }
}

fn emit(tx: &Sender<LiveEvent>, wake: &Arc<dyn Fn() + Send + Sync>, ev: LiveEvent) {
    if tx.send(ev).is_ok() {
        wake();
    }
}

fn run_live_transcription(
    input: LiveAudioInput,
    event_tx: &Sender<LiveEvent>,
    cmd_rx: &Receiver<LiveCommand>,
    wake: &Arc<dyn Fn() + Send + Sync>,
) {
    emit(event_tx, wake, LiveEvent::StatusChanged(LiveStatus::Starting));

    let config = match discover_stt_config() {
        Ok(cfg) => cfg,
        Err(err) => {
            emit(
                event_tx,
                wake,
                LiveEvent::Notice {
                    status: Some(LiveStatus::Unavailable),
                    detail: err.status_message().to_string(),
                },
            );
            return;
        }
    };

    let mut stt = match SttProcess::spawn(&config) {
        Ok(proc) => proc,
        Err(detail) => {
            emit(
                event_tx,
                wake,
                LiveEvent::Notice {
                    status: Some(LiveStatus::Unavailable),
                    detail,
                },
            );
            return;
        }
    };

    let Some(mut stdin) = stt.take_stdin() else {
        return;
    };
    let stt_rx = stt.events_rx().clone();
    let kill_handle = stt.kill_handle();

    let control = AudioControl::new();
    let (pcm_tx, pcm_rx) = bounded::<Vec<u8>>(PCM_CHANNEL_CAPACITY);

    let writer_control = Arc::clone(&control);
    let writer_rx = pcm_rx.clone();
    let _writer_thread = thread::Builder::new()
        .name("envivo-stt-stdin".into())
        .spawn(move || {
            while let Ok(chunk) = writer_rx.recv() {
                if writer_control.is_stopped() {
                    break;
                }
                if stdin.write_all(&chunk).is_err() {
                    break;
                }
            }
        });

    let notice = |detail: String| {
        emit(
            event_tx,
            wake,
            LiveEvent::Notice {
                status: None,
                detail,
            },
        );
    };
    let start_capture = |source: Source, tx_pcm: Sender<Vec<u8>>| {
        let tx = event_tx.clone();
        let wake = Arc::clone(wake);
        Capture::spawn(source, Arc::clone(&control), tx_pcm, move |detail| {
            emit(
                &tx,
                &wake,
                LiveEvent::Notice {
                    status: None,
                    detail,
                },
            );
        })
    };

    let mut capture = None;
    let is_synthetic = matches!(input, LiveAudioInput::SyntheticPcm { .. });
    let (audio_picker, live_pcm_tx) = match input {
        LiveAudioInput::Loopback(picker) => {
            let preferred = picker.0.lock().expect("selector de audio").selected.clone();
            let selected = match preferred.restore() {
                Ok(source) => {
                    capture = Some(start_capture(source.clone(), pcm_tx.clone()));
                    source
                }
                Err(detail) => {
                    notice(detail);
                    preferred
                }
            };
            picker.0.lock().expect("selector de audio").selected = selected;
            (Some(picker), Some(pcm_tx))
        }
        LiveAudioInput::SyntheticPcm {
            path,
            duration_secs,
        } => {
            spawn_synthetic_pcm_once_and_close(path, duration_secs, Arc::clone(&control), pcm_tx);
            (None, None)
        }
    };

    emit(event_tx, wake, LiveEvent::StatusChanged(LiveStatus::Listening));

    loop {
        select! {
            recv(cmd_rx) -> cmd => {
                match cmd {
                    Ok(LiveCommand::TogglePause) => {
                        let paused = control.toggle_paused();
                        let next = if paused { LiveStatus::Paused } else { LiveStatus::Listening };
                        emit(event_tx, wake, LiveEvent::StatusChanged(next));
                    }
                    Ok(LiveCommand::RefreshAudioSources) => {
                        if let Some(picker) = &audio_picker {
                            match discover() {
                                Ok(sources) => {
                                    picker.0.lock().expect("selector de audio").available = sources.into();
                                    wake();
                                }
                                Err(detail) => notice(detail),
                            }
                        }
                    }
                    Ok(LiveCommand::SelectAudioSource(source)) => {
                        if let (Some(picker), Some(tx_pcm)) = (&audio_picker, &live_pcm_tx) {
                            let already = capture.as_ref().is_some_and(Capture::is_running)
                                && picker.0.lock().expect("selector de audio").selected == source;
                            if !already {
                                if let Some(prev) = capture.take() { prev.stop(); }
                                pcm_rx.try_iter().for_each(drop);
                                picker.0.lock().expect("selector de audio").selected = source.clone();
                                capture = Some(start_capture(source, tx_pcm.clone()));
                            }
                        }
                    }
                    Ok(LiveCommand::Stop) | Err(_) => {
                        emit(event_tx, wake, LiveEvent::StatusChanged(LiveStatus::Stopped));
                        break;
                    }
                }
            }
            recv(stt_rx) -> ev => {
                match ev {
                    Ok(SttEvent::Ready { .. }) => {}
                    Ok(SttEvent::Partial { text, .. }) => {
                        if !control.is_paused() {
                            emit(event_tx, wake, LiveEvent::Partial(text));
                        }
                    }
                    Ok(SttEvent::Endpoint { text, .. }) => {
                        if !control.is_paused() {
                            emit(event_tx, wake, LiveEvent::Final(text));
                        }
                    }
                    Ok(SttEvent::Closed) | Err(_) => {
                        if is_synthetic {
                            emit(event_tx, wake, LiveEvent::AudioEnded);
                        } else {
                            emit(event_tx, wake, LiveEvent::Notice {
                                status: Some(LiveStatus::Unavailable),
                                detail: "Se cerró el motor de voz. La sesión se interrumpió.".into(),
                            });
                        }
                        break;
                    }
                }
            }
        }
    }

    control.stop();
    if let Some(capture) = capture {
        capture.stop();
    }
    kill_handle.kill_detached();
}
