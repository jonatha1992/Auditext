//! Orquestación de sesión en vivo: audio, STT, detector, coach, TTS e historial.

use std::io::Write;
use std::path::PathBuf;
use std::sync::Arc;
use std::thread;
use std::time::{Duration, Instant};

use crossbeam_channel::{Receiver, Sender, bounded, select, tick, unbounded};

use crate::audio::loopback::{AudioControl, Capture};
use crate::audio::sources::{AudioPicker, discover};
use crate::coach::{ChainConfig, CoachSession, ProviderChain};
use crate::detector::{
    CLASSIFIER_TIMEOUT, ClassifierBackend, GroqQuestionClassifier, QuestionClassifier, TurnTracker,
};
use crate::domain::events::{AppCommand, UiEvent};
use crate::domain::turn::SessionStatus;
use crate::interview::Preparation;
use crate::rag::catalog::default_index_root;

use super::config::discover_stt_config;
use super::env::build_coach_runtime;
pub(crate) use super::env::find_dotenv_path;
use super::material::SessionMaterial;
use super::pipeline::{PipelineContext, emit, handle_turn_action};
use super::process::{SttEvent, SttProcess};
use super::synthetic_pcm::spawn_synthetic_pcm_feeder;

const PCM_CHANNEL_CAPACITY: usize = 32;
const WATCHDOG_TICK: Duration = Duration::from_millis(100);

#[derive(Debug, Clone)]
pub enum AudioSource {
    Loopback(AudioPicker),
    SyntheticPcm {
        path: PathBuf,
        duration_secs: Option<u64>,
        once: bool,
    },
}

pub fn spawn_live_session<F>(
    source: AudioSource,
    event_tx: Sender<UiEvent>,
    cmd_rx: Receiver<AppCommand>,
    wake_ui: F,
) where
    F: Fn() + Send + Sync + 'static,
{
    let _ = spawn_session(source, event_tx, cmd_rx, None, wake_ui);
}

pub(crate) fn spawn_session(
    source: AudioSource,
    event_tx: Sender<UiEvent>,
    cmd_rx: Receiver<AppCommand>,
    interview: Option<Preparation>,
    wake_ui: impl Fn() + Send + Sync + 'static,
) -> thread::JoinHandle<()> {
    let wake: Arc<dyn Fn() + Send + Sync> = Arc::new(wake_ui);
    thread::Builder::new()
        .name("resolver-session".into())
        .spawn(move || {
            run_session(source, &event_tx, &cmd_rx, interview.as_ref(), &wake);
        })
        .expect("no se pudo crear el hilo de sesión")
}

fn run_session(
    source: AudioSource,
    event_tx: &Sender<UiEvent>,
    cmd_rx: &Receiver<AppCommand>,
    interview: Option<&Preparation>,
    wake: &Arc<dyn Fn() + Send + Sync>,
) {
    emit(
        event_tx,
        wake,
        UiEvent::StatusChanged(SessionStatus::Starting),
    );

    let runtime = match build_coach_runtime() {
        Ok(rt) => rt,
        Err(detail) => {
            emit(
                event_tx,
                wake,
                UiEvent::StatusNotice {
                    status: Some(SessionStatus::Unavailable),
                    detail,
                },
            );
            return;
        }
    };

    let dotenv_path = find_dotenv_path();
    let chain = match ProviderChain::from_env(dotenv_path.as_deref(), ChainConfig::default()) {
        Ok(c) => Arc::new(c),
        Err(detail) => {
            emit(
                event_tx,
                wake,
                UiEvent::StatusNotice {
                    status: Some(SessionStatus::Unavailable),
                    detail,
                },
            );
            runtime.shutdown_background();
            return;
        }
    };
    eprintln!("[coach] providers={:?}", chain.configured_names());
    let coach = CoachSession::new(chain, runtime.handle().clone());
    let mut material = interview.is_none().then(|| SessionMaterial::load(default_index_root(), |event| emit(event_tx, wake, event)));
    let interview_material = match interview.map(Preparation::load_material).transpose() {
        Ok(material) => material.flatten(),
        Err(detail) => {
            emit(event_tx, wake, UiEvent::StatusNotice { status: Some(SessionStatus::Unavailable), detail });
            runtime.shutdown_background();
            return;
        }
    };
    let classifier_backend = GroqQuestionClassifier::from_env(dotenv_path.as_deref())
        .map(|g| Arc::new(g) as Arc<dyn ClassifierBackend>);
    let classifier = QuestionClassifier::new(classifier_backend, CLASSIFIER_TIMEOUT);
    let material_title = material.as_ref().and_then(|m| m.current.as_ref()).or(interview_material.as_ref())
        .map_or_else(|| interview.map_or("", |p| p.role.as_str()), |m| m.title.as_str());
    let mut tracker = TurnTracker::new(material_title);

    let config = match discover_stt_config() {
        Ok(cfg) => cfg,
        Err(err) => {
            emit(
                event_tx,
                wake,
                UiEvent::StatusNotice {
                    status: Some(SessionStatus::Unavailable),
                    detail: err.status_message().to_string(),
                },
            );
            runtime.shutdown_background();
            return;
        }
    };

    let mut stt = match SttProcess::spawn(&config) {
        Ok(proc) => proc,
        Err(detail) => {
            emit(
                event_tx,
                wake,
                UiEvent::StatusNotice {
                    status: Some(SessionStatus::Unavailable),
                    detail,
                },
            );
            runtime.shutdown_background();
            return;
        }
    };

    let Some(mut stdin) = stt.take_stdin() else {
        runtime.shutdown_background();
        return;
    };
    let stt_rx = stt.events_rx().clone();
    let kill_handle = stt.kill_handle();

    let control = AudioControl::new();
    let (pcm_tx, pcm_rx) = bounded::<Vec<u8>>(PCM_CHANNEL_CAPACITY);

    // Hilo escritor: vacía bloques PCM hacia el stdin del subproceso sin bloquear captura.
    let writer_control = Arc::clone(&control);
    let writer_rx = pcm_rx.clone();
    let _writer_thread = thread::Builder::new()
        .name("resolver-stt-stdin".into())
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

    let notice = |detail| emit(event_tx, wake, UiEvent::StatusNotice { status: None, detail });
    let start_capture = |source| {
        let tx = event_tx.clone();
        let wake = Arc::clone(wake);
        Capture::spawn(source, Arc::clone(&control), pcm_tx.clone(), move |detail| {
            emit(&tx, &wake, UiEvent::StatusNotice { status: None, detail });
        })
    };
    let mut capture = None;
    let audio_picker = match source {
        AudioSource::Loopback(picker) => {
            let preferred = interview.map(|p| &p.audio)
                .unwrap_or_else(|| material.as_ref().expect("material de Resolver").audio_source());
            let selected = match preferred.restore() {
                Ok(source) => {
                    capture = Some(start_capture(source.clone()));
                    source
                }
                Err(detail) => {
                    notice(detail);
                    preferred.clone()
                }
            };
            picker.0.lock().expect("selector de audio").selected = selected;
            Some(picker)
        }
        AudioSource::SyntheticPcm { path, duration_secs, once } => {
            spawn_synthetic_pcm_feeder(path, duration_secs, once, Arc::clone(&control), pcm_tx.clone());
            None
        }
    };

    emit(
        event_tx,
        wake,
        UiEvent::StatusChanged(SessionStatus::Listening),
    );

    let (mut classified_tx, mut classified_rx) = unbounded::<(String, String, Option<Instant>)>();
    let watchdog_rx = tick(WATCHDOG_TICK);
    let mut last_heard = String::new();
    loop {
        let action = select! {
            recv(cmd_rx) -> cmd => {
                match cmd {
                    Ok(AppCommand::TogglePause) => {
                        let paused = control.toggle_paused();
                        if paused {
                            classifier.cancel_all();
                            tracker.reset_active_speech();
                        }
                        let next = if paused {
                            SessionStatus::Paused
                        } else {
                            SessionStatus::Listening
                        };
                        emit(event_tx, wake, UiEvent::StatusChanged(next));
                    }
                    Ok(AppCommand::SelectSubject(id)) => {
                        let Some(material) = &mut material else { continue };
                        let event = match material.select(&id) {
                            Ok(subject) => {
                                classifier.cancel_all();
                                (classified_tx, classified_rx) = unbounded();
                                tracker.set_material(&subject.title);
                                UiEvent::SubjectSelected(subject)
                            }
                            Err(detail) => UiEvent::StatusNotice { status: None, detail },
                        };
                        emit(event_tx, wake, event);
                    }
                    Ok(AppCommand::ReloadSubjects) => {
                        if let Some(material) = &mut material {
                            let subjects = material.reload();
                            emit(event_tx, wake, UiEvent::SubjectsLoaded(subjects));
                        }
                    }
                    Ok(AppCommand::RefreshAudioSources) => {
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
                    Ok(AppCommand::SelectAudioSource(source)) => {
                        if let Some(picker) = &audio_picker {
                            let already_listening = capture.as_ref().is_some_and(Capture::is_running)
                                && picker.0.lock().expect("selector de audio").selected == source;
                            if !already_listening {
                                if let Some(previous) = capture.take() { previous.stop(); }
                                pcm_rx.try_iter().for_each(drop);
                                classifier.cancel_all();
                                (classified_tx, classified_rx) = unbounded();
                                tracker.reset_active_speech();
                                last_heard.clear();
                                picker.0.lock().expect("selector de audio").selected = source.clone();
                                capture = Some(start_capture(source.clone()));
                                emit(event_tx, wake, UiEvent::HeardUpdated { text: String::new() });
                                if let Some(material) = &mut material
                                    && let Err(detail) = material.save_audio_source(source) { notice(detail); }
                            }
                        }
                    }
                    Ok(AppCommand::Stop) | Err(_) => {
                        emit(event_tx, wake, UiEvent::StatusChanged(SessionStatus::Stopped));
                        break;
                    }
                }
                continue;
            }
            recv(stt_rx) -> ev => {
                let (text, endpoint) = match ev {
                    Ok(SttEvent::Partial { text, .. }) => (text, false),
                    Ok(SttEvent::Endpoint { text, .. }) => (text, true),
                    Ok(SttEvent::Ready { .. }) => continue,
                    Ok(SttEvent::Closed) | Err(_) => {
                        coach.stop();
                        emit(event_tx, wake, UiEvent::StatusNotice {
                            status: Some(SessionStatus::Unavailable),
                            detail: "Se cerró el motor de voz. La sesión se interrumpió.".into(),
                        });
                        break;
                    }
                };
                if control.is_paused() {
                    continue;
                }
                let trimmed = text.trim();
                if !trimmed.is_empty() && trimmed != last_heard {
                    last_heard.clear();
                    last_heard.push_str(trimmed);
                    emit(event_tx, wake, UiEvent::HeardUpdated { text: last_heard.clone() });
                }
                if !endpoint {
                    tracker.on_partial(trimmed, Instant::now());
                    continue;
                }
                if interview.is_some() && !trimmed.is_empty() {
                    emit(event_tx, wake, UiEvent::SpeechSegment(trimmed.to_owned()));
                }
                tracker.on_endpoint(trimmed, Instant::now())
            }
            recv(watchdog_rx) -> _ => {
                if control.is_paused() { continue; }
                tracker.on_tick(Instant::now())
            }
            recv(classified_rx) -> msg => {
                if let Ok((raw_turn, question, speech_end)) = msg && !control.is_paused() {
                    crate::detector::TurnAction::Accepted(tracker.accept_classified(&raw_turn, question, speech_end))
                } else {
                    continue;
                }
            }
        };
        handle_turn_action(action, &PipelineContext {
            tracker: &tracker,
            classifier: &classifier,
            coach: &coach,
            material: material.as_ref().and_then(|m| m.current.as_ref()).or(interview_material.as_ref()),
            interview,
            rt_handle: runtime.handle(),
            classified_tx: &classified_tx,
            event_tx,
            wake,
        });
    }

    control.stop();
    if let Some(capture) = capture { capture.stop(); }
    classifier.cancel_all();
    coach.stop();
    kill_handle.kill_detached();
    runtime.shutdown_background();
}
