//! Dictado por micrófono con Vosk para responder turnos del simulador.

use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use crossbeam_channel::{Receiver, bounded};

use crate::audio::mic::capture_microphone;
use crate::audio::pcm::{TARGET_SAMPLE_RATE, pcm16_to_le_bytes};
use crate::stt::config::discover_stt_config;
use crate::stt::process::{SttEvent, SttProcess};

const MAX_DICTATION_SECS: u64 = 90;
const VOSK_TIMEOUT: Duration = Duration::from_secs(20);

pub struct DictationJob {
    stop_capture: Arc<AtomicBool>,
    cancel_all: Arc<AtomicBool>,
    result: Receiver<Result<String, String>>,
    worker: Option<JoinHandle<()>>,
}

impl DictationJob {
    pub fn start(wake: impl Fn() + Send + Sync + 'static) -> Self {
        let stop_capture = Arc::new(AtomicBool::new(false));
        let cancel_all = Arc::new(AtomicBool::new(false));
        let stop_w = Arc::clone(&stop_capture);
        let cancel_w = Arc::clone(&cancel_all);
        let (tx, result) = bounded(1);
        let worker = thread::Builder::new()
            .name("interview-dictation".into())
            .spawn(move || {
                let outcome = record_and_transcribe(&stop_w, &cancel_w);
                let _ = tx.send(outcome);
                wake();
            })
            .ok();
        Self { stop_capture, cancel_all, result, worker }
    }

    pub fn stop(&self) {
        self.stop_capture.store(true, Ordering::Release);
    }

    pub fn try_finish(&mut self) -> Option<Result<String, String>> {
        let outcome = self.result.try_recv().ok()?;
        if let Some(handle) = self.worker.take() {
            let _ = handle.join();
        }
        Some(outcome)
    }

    pub fn shutdown(&mut self) {
        self.stop_capture.store(true, Ordering::Release);
        self.cancel_all.store(true, Ordering::Release);
        if let Some(handle) = self.worker.take() {
            let _ = handle.join();
        }
    }
}

fn record_and_transcribe(stop_capture: &Arc<AtomicBool>, cancel_all: &AtomicBool) -> Result<String, String> {
    let captured = capture_microphone(
        None,
        Some(Duration::from_secs(MAX_DICTATION_SECS)),
        stop_capture,
        |_| {},
    )?;
    if cancel_all.load(Ordering::Acquire) {
        return Err("Dictado cancelado.".into());
    }
    if captured.samples.is_empty() {
        return Err("No se capturó audio del micrófono.".into());
    }
    let cfg = discover_stt_config().map_err(|e| e.status_message().to_string())?;
    let mut proc = SttProcess::spawn(&cfg)?;
    let mut pcm = pcm16_to_le_bytes(&captured.samples);
    pcm.resize(pcm.len() + (TARGET_SAMPLE_RATE as usize) * 3, 0);
    for chunk in pcm.chunks(6_400) {
        proc.write_pcm(chunk)
            .map_err(|e| format!("Error enviando audio a Vosk: {e}"))?;
    }
    proc.close_stdin();

    let mut endpoints = Vec::new();
    let mut last_partial = String::new();
    let deadline = Instant::now() + VOSK_TIMEOUT;
    loop {
        if cancel_all.load(Ordering::Acquire) {
            return Err("Dictado cancelado.".into());
        }
        if Instant::now() >= deadline {
            return Err("Vosk no terminó de transcribir el dictado a tiempo.".into());
        }
        match proc.events_rx().recv_timeout(Duration::from_millis(100)) {
            Ok(SttEvent::Endpoint { text, .. }) => {
                let t = text.trim();
                if !t.is_empty() {
                    endpoints.push(t.to_string());
                }
            }
            Ok(SttEvent::Partial { text, .. }) => {
                let t = text.trim();
                if !t.is_empty() {
                    last_partial = t.to_string();
                }
            }
            Ok(SttEvent::Closed) | Err(crossbeam_channel::RecvTimeoutError::Disconnected) => break,
            Ok(SttEvent::Ready { .. }) | Err(crossbeam_channel::RecvTimeoutError::Timeout) => {}
        }
    }
    let text = if endpoints.is_empty() { last_partial } else { endpoints.join(" ") };
    if text.trim().is_empty() {
        Err("No se reconoció voz en el dictado.".into())
    } else {
        Ok(text.trim().to_owned())
    }
}
