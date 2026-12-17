//! Estado y coordinación de la pantalla Probar micrófono.

pub mod levels;
pub mod view;
pub mod worker;

use std::path::PathBuf;
use std::time::{Duration, Instant};

use crossbeam_channel::{Receiver, Sender, unbounded};
use eframe::egui;

use crate::audio::mic::{MicDevice, stop_playback};
use crate::history::database_path;

use self::levels::{
    EvaluationSummary, LevelStats, StatusTone, TEST_DURATION_SECS, evaluate_recording,
};
use self::worker::{
    MicTestEvent, MicTestResult, WorkerHandle, save_preferred_microphone, spawn_discover_devices,
    spawn_live_monitor, spawn_mic_test,
};

pub const TEST_TIMEOUT: Duration = Duration::from_secs(90);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MicPhase {
    Idle,
    Monitoring,
    Recording,
    Transcribing,
}

pub struct MicTestScreenState {
    pub devices: Vec<MicDevice>,
    pub selected_idx: usize,
    pub preferred_name: Option<String>,
    pub phase: MicPhase,
    pub live_stats: LevelStats,
    pub elapsed_secs: f32,
    pub status_text: String,
    pub status_tone: StatusTone,
    pub transcription_text: String,
    pub result: Option<MicTestResult>,
    pub evaluation: Option<EvaluationSummary>,
    pub synthetic_pcm: Option<PathBuf>,
    synthetic_started: bool,
    devices_loaded: bool,
    token: u64,
    event_tx: Sender<MicTestEvent>,
    event_rx: Receiver<MicTestEvent>,
    active_worker: Option<WorkerHandle>,
    test_deadline: Option<Instant>,
}

impl MicTestScreenState {
    pub fn new(synthetic_pcm: Option<PathBuf>) -> Self {
        let (event_tx, event_rx) = unbounded();
        Self {
            devices: Vec::new(),
            selected_idx: 0,
            preferred_name: None,
            phase: MicPhase::Idle,
            live_stats: LevelStats::default(),
            elapsed_secs: 0.0,
            status_text: "Elegí un micrófono y hablá durante toda la prueba.".into(),
            status_tone: StatusTone::Muted,
            transcription_text: "Acá aparecerá exactamente lo que Auditext entendió.".into(),
            result: None,
            evaluation: None,
            synthetic_pcm,
            synthetic_started: false,
            devices_loaded: false,
            token: 0,
            event_tx,
            event_rx,
            active_worker: None,
            test_deadline: None,
        }
    }

    pub fn ensure_initialized(&mut self, ctx: &egui::Context) {
        if !self.devices_loaded && self.synthetic_pcm.is_none() {
            self.devices_loaded = true;
            self.refresh_devices(ctx);
        }
        if self.synthetic_pcm.is_some() && !self.synthetic_started {
            self.synthetic_started = true;
            self.start_test(ctx);
        }
    }

    pub fn selected_device(&self) -> Option<&MicDevice> {
        self.devices.get(self.selected_idx)
    }

    pub fn selected_label(&self) -> String {
        if let Some(path) = &self.synthetic_pcm {
            let name = path
                .file_name()
                .and_then(|n| n.to_str())
                .unwrap_or("audio.wav");
            return format!("Entrada sintética ({name})");
        }
        self.selected_device()
            .map(|d| d.name.clone())
            .unwrap_or_else(|| "Sin micrófonos".into())
    }

    pub fn is_busy(&self) -> bool {
        matches!(self.phase, MicPhase::Recording | MicPhase::Transcribing)
    }

    pub fn is_monitoring(&self) -> bool {
        self.phase == MicPhase::Monitoring
    }

    pub fn refresh_devices(&mut self, ctx: &egui::Context) {
        if self.is_busy() {
            return;
        }
        let wake_ctx = ctx.clone();
        spawn_discover_devices(database_path(), self.event_tx.clone(), move || {
            wake_ctx.request_repaint();
        });
    }

    pub fn toggle_monitor(&mut self, ctx: &egui::Context) {
        if self.is_busy() {
            return;
        }
        if self.is_monitoring() {
            self.stop_worker();
            self.phase = MicPhase::Idle;
            self.live_stats = LevelStats::default();
            self.status_text = "Medidor detenido.".into();
            self.status_tone = StatusTone::Muted;
            return;
        }
        let Some(dev) = self.selected_device().cloned() else {
            self.status_text = "No hay micrófonos disponibles para medir.".into();
            self.status_tone = StatusTone::Warn;
            return;
        };
        self.stop_worker();
        self.token = self.token.wrapping_add(1);
        self.phase = MicPhase::Monitoring;
        self.live_stats = LevelStats::default();
        self.status_text = format!("Midiendo nivel en vivo · {}", dev.name);
        self.status_tone = StatusTone::Ok;
        let wake_ctx = ctx.clone();
        self.active_worker = Some(spawn_live_monitor(
            self.token,
            Some(dev.id),
            self.event_tx.clone(),
            move || wake_ctx.request_repaint(),
        ));
    }

    pub fn start_test(&mut self, ctx: &egui::Context) {
        if self.is_busy() {
            return;
        }
        if self.synthetic_pcm.is_none() && self.selected_device().is_none() {
            self.status_text = "No se detectaron micrófonos para probar.".into();
            self.status_tone = StatusTone::Warn;
            return;
        }
        stop_playback();
        self.stop_worker();
        self.token = self.token.wrapping_add(1);
        self.phase = MicPhase::Recording;
        self.result = None;
        self.evaluation = None;
        self.live_stats = LevelStats::default();
        self.elapsed_secs = 0.0;
        self.status_text = format!(
            "Grabando {:.0} segundos. Decí: «Hola, estoy probando mi micrófono».",
            TEST_DURATION_SECS
        );
        self.status_tone = StatusTone::Warn;
        self.transcription_text = "Grabando audio de prueba...".into();
        self.test_deadline = Some(Instant::now() + TEST_TIMEOUT);

        let mic_name = self.selected_label();
        let dev_id = self.selected_device().map(|d| d.id.clone());
        let wake_ctx = ctx.clone();
        self.active_worker = Some(spawn_mic_test(
            self.token,
            mic_name,
            dev_id,
            self.synthetic_pcm.clone(),
            self.event_tx.clone(),
            move || wake_ctx.request_repaint(),
        ));
    }

    pub fn play_result(&mut self) {
        let Some(res) = &self.result else {
            return;
        };
        if let Err(err) = res.recording.play() {
            self.status_text = err;
            self.status_tone = StatusTone::Danger;
        }
    }

    pub fn use_microphone(&mut self) {
        let Some(res) = &self.result else {
            return;
        };
        match save_preferred_microphone(&database_path(), &res.microphone_name) {
            Ok(()) => {
                self.preferred_name = Some(res.microphone_name.clone());
                self.status_text = format!(
                    "{} quedó seleccionado para Resolver y Práctica oral.",
                    res.microphone_name
                );
                self.status_tone = StatusTone::Ok;
            }
            Err(err) => {
                self.status_text = err;
                self.status_tone = StatusTone::Danger;
            }
        }
    }

    pub fn drain_events(&mut self) -> bool {
        let mut completed_for_diag = false;
        while let Ok(ev) = self.event_rx.try_recv() {
            match ev {
                MicTestEvent::DevicesLoaded {
                    devices,
                    preferred,
                    error,
                } => {
                    self.preferred_name = preferred.clone();
                    let prev_id = self.selected_device().map(|d| d.id.clone());
                    self.devices = devices;
                    self.selected_idx = preferred
                        .as_deref()
                        .and_then(|name| self.devices.iter().position(|d| d.name == name))
                        .or_else(|| {
                            prev_id
                                .as_deref()
                                .and_then(|id| self.devices.iter().position(|d| d.id == id))
                        })
                        .unwrap_or(0);
                    if let Some(err) = error
                        && self.synthetic_pcm.is_none()
                    {
                        self.status_text = err;
                        self.status_tone = StatusTone::Danger;
                    }
                }
                MicTestEvent::LiveLevel {
                    token,
                    stats,
                    elapsed_secs,
                } if token == self.token => {
                    self.live_stats = stats;
                    if let Some(secs) = elapsed_secs {
                        self.elapsed_secs = secs;
                    }
                }
                MicTestEvent::Transcribing { token, stats } if token == self.token => {
                    self.phase = MicPhase::Transcribing;
                    self.live_stats = stats;
                    self.status_text = "Transcribiendo prueba con Vosk...".into();
                    self.status_tone = StatusTone::Warn;
                }
                MicTestEvent::TestFinished { token, result } if token == self.token => {
                    self.phase = MicPhase::Idle;
                    self.active_worker = None;
                    self.test_deadline = None;
                    self.live_stats = result.stats;
                    let eval = evaluate_recording(
                        result.stats,
                        result.captured_secs,
                        result.requested_secs,
                        &result.endpoint_name,
                        &result.transcription,
                    );
                    self.status_text = eval.headline.clone();
                    self.status_tone = eval.tone;
                    self.transcription_text = result.transcription_error.as_ref().map_or_else(
                        || eval.detail.clone(),
                        |err| format!("No se pudo transcribir la prueba: {err}"),
                    );
                    self.evaluation = Some(eval);
                    self.result = Some(result);
                    if self.synthetic_pcm.is_some() {
                        completed_for_diag = true;
                    }
                }
                MicTestEvent::TestFailed { token, message } if token == self.token => {
                    self.phase = MicPhase::Idle;
                    self.active_worker = None;
                    self.test_deadline = None;
                    self.status_text = message;
                    self.status_tone = StatusTone::Danger;
                    if self.synthetic_pcm.is_some() {
                        completed_for_diag = true;
                    }
                }
                MicTestEvent::MonitorEnded { token, error }
                    if token == self.token && self.phase == MicPhase::Monitoring =>
                {
                    self.phase = MicPhase::Idle;
                    self.active_worker = None;
                    if let Some(err) = error {
                        self.status_text = err;
                        self.status_tone = StatusTone::Danger;
                    }
                }
                _ => {}
            }
        }
        self.check_watchdog(Instant::now());
        completed_for_diag
    }

    fn check_watchdog(&mut self, now: Instant) -> bool {
        let Some(deadline) = self.test_deadline else {
            return false;
        };
        if now < deadline {
            return false;
        }
        self.test_deadline = None;
        let mic_name = self.selected_label();
        self.token = self.token.wrapping_add(1);
        if let Some(mut worker) = self.active_worker.take() {
            worker.cancel();
        }
        self.phase = MicPhase::Idle;
        self.live_stats = LevelStats::default();
        self.status_text = format!(
            "{mic_name} no respondió en {} segundos. Probá con otro micrófono o revisá Ajustes → Bitácora de errores.",
            TEST_TIMEOUT.as_secs()
        );
        self.transcription_text = "Prueba cancelada por tiempo de espera.".into();
        self.status_tone = StatusTone::Danger;
        true
    }

    fn stop_worker(&mut self) {
        if let Some(mut worker) = self.active_worker.take() {
            worker.cancel();
        }
        self.test_deadline = None;
        self.token = self.token.wrapping_add(1);
    }

    pub fn on_leave(&mut self) {
        stop_playback();
        if self.phase != MicPhase::Idle {
            self.stop_worker();
            self.phase = MicPhase::Idle;
            self.live_stats = LevelStats::default();
            self.status_text = "Prueba detenida.".into();
            self.status_tone = StatusTone::Muted;
            if self.result.is_none() {
                self.transcription_text = "Acá aparecerá exactamente lo que Auditext entendió.".into();
            }
        }
    }

    pub fn shutdown(&mut self) {
        stop_playback();
        if let Some(mut worker) = self.active_worker.take() {
            worker.stop_and_join();
        }
        self.test_deadline = None;
        self.phase = MicPhase::Idle;
    }
}

#[cfg(test)]
mod tests;

