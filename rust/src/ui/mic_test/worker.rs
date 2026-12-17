//! Hilos de captura, monitoreo de nivel (~30 fps), transcripción Vosk y preferencia en SQLite.

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use crossbeam_channel::Sender;
use rusqlite::{Connection, OptionalExtension, params};

use crate::audio::mic::{
    MicDevice, Recording, capture_microphone, discover_microphones, read_pcm_wav_16k_mono,
};
use crate::audio::pcm::{TARGET_SAMPLE_RATE, pcm16_to_le_bytes};
use crate::stt::config::discover_stt_config;
use crate::stt::process::{SttEvent, SttProcess};

use super::levels::{AUDIBLE_LEVEL, LevelStats, TEST_DURATION_SECS, compute_level_stats};

pub const PREFERRED_MICROPHONE_SETTING: &str = "preferred_microphone";
const LEVEL_EMIT_INTERVAL: Duration = Duration::from_millis(33);
const SYNTHETIC_CHUNK_SAMPLES: usize = 533;
const SYNTHETIC_CHUNK_DELAY: Duration = Duration::from_millis(33);
const VOSK_TIMEOUT: Duration = Duration::from_secs(15);

#[derive(Debug)]
pub struct MicTestResult {
    pub microphone_name: String,
    pub endpoint_name: String,
    pub stats: LevelStats,
    pub captured_secs: f32,
    pub requested_secs: f32,
    pub transcription: String,
    pub recording: Recording,
    pub transcription_error: Option<String>,
}

#[derive(Debug)]
pub enum MicTestEvent {
    DevicesLoaded {
        devices: Vec<MicDevice>,
        preferred: Option<String>,
        error: Option<String>,
    },
    LiveLevel {
        token: u64,
        stats: LevelStats,
        elapsed_secs: Option<f32>,
    },
    Transcribing {
        token: u64,
        stats: LevelStats,
    },
    TestFinished {
        token: u64,
        result: MicTestResult,
    },
    TestFailed {
        token: u64,
        message: String,
    },
    MonitorEnded {
        token: u64,
        error: Option<String>,
    },
}

pub struct WorkerHandle {
    stop: Arc<AtomicBool>,
    join: Option<JoinHandle<()>>,
}

impl WorkerHandle {
    pub fn cancel(&mut self) {
        self.stop.store(true, Ordering::Release);
    }

    pub fn stop_and_join(&mut self) {
        self.stop.store(true, Ordering::Release);
        if let Some(handle) = self.join.take() {
            let _ = handle.join();
        }
    }
}

impl Drop for WorkerHandle {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Release);
    }
}

pub fn spawn_discover_devices(
    db_path: PathBuf,
    tx: Sender<MicTestEvent>,
    wake: impl Fn() + Send + 'static,
) {
    let _ = thread::Builder::new()
        .name("mic-discover".into())
        .spawn(move || {
            let preferred = load_preferred_microphone(&db_path);
            let (devices, error) = match discover_microphones() {
                Ok(list) => (list, None),
                Err(err) => (Vec::new(), Some(err)),
            };
            let _ = tx.send(MicTestEvent::DevicesLoaded {
                devices,
                preferred,
                error,
            });
            wake();
        });
}

pub fn spawn_live_monitor(
    token: u64,
    device_id: Option<String>,
    tx: Sender<MicTestEvent>,
    wake: impl Fn() + Send + 'static,
) -> WorkerHandle {
    let stop = Arc::new(AtomicBool::new(false));
    let stop_bg = Arc::clone(&stop);
    let join = thread::Builder::new()
        .name("mic-monitor".into())
        .spawn(move || {
            let mut last_emit = Instant::now() - LEVEL_EMIT_INTERVAL;
            let res = capture_microphone(device_id.as_deref(), None, &stop_bg, |chunk| {
                if last_emit.elapsed() >= LEVEL_EMIT_INTERVAL {
                    last_emit = Instant::now();
                    let stats = compute_level_stats(chunk);
                    let _ = tx.send(MicTestEvent::LiveLevel {
                        token,
                        stats,
                        elapsed_secs: None,
                    });
                    wake();
                }
            });
            let error = res.err().filter(|_| !stop_bg.load(Ordering::Acquire));
            let _ = tx.send(MicTestEvent::MonitorEnded { token, error });
            wake();
        })
        .ok();
    WorkerHandle { stop, join }
}

pub fn spawn_mic_test(
    token: u64,
    microphone_name: String,
    device_id: Option<String>,
    synthetic_pcm: Option<PathBuf>,
    tx: Sender<MicTestEvent>,
    wake: impl Fn() + Send + 'static,
) -> WorkerHandle {
    let stop = Arc::new(AtomicBool::new(false));
    let stop_bg = Arc::clone(&stop);
    let join = thread::Builder::new()
        .name("mic-test".into())
        .spawn(move || {
            let outcome = run_mic_test(
                token,
                &microphone_name,
                device_id.as_deref(),
                synthetic_pcm.as_deref(),
                &stop_bg,
                &tx,
                &wake,
            );
            if stop_bg.load(Ordering::Acquire) {
                return;
            }
            match outcome {
                Ok(result) => {
                    let _ = tx.send(MicTestEvent::TestFinished { token, result });
                }
                Err(message) => {
                    let _ = tx.send(MicTestEvent::TestFailed { token, message });
                }
            }
            wake();
        })
        .ok();
    WorkerHandle { stop, join }
}

fn run_mic_test(
    token: u64,
    microphone_name: &str,
    device_id: Option<&str>,
    synthetic_pcm: Option<&Path>,
    stop: &Arc<AtomicBool>,
    tx: &Sender<MicTestEvent>,
    wake: &(impl Fn() + Send),
) -> Result<MicTestResult, String> {
    let (endpoint_name, samples, requested_secs) = if let Some(path) = synthetic_pcm {
        let samples = capture_synthetic_pcm(path, token, stop, tx, wake)?;
        let dur = samples.len() as f32 / TARGET_SAMPLE_RATE as f32;
        (
            format!("PCM sintético ({})", path.file_name().and_then(|n| n.to_str()).unwrap_or("archivo")),
            samples,
            dur,
        )
    } else {
        let started = Instant::now();
        let mut last_emit = Instant::now() - LEVEL_EMIT_INTERVAL;
        let out = capture_microphone(
            device_id,
            Some(Duration::from_secs_f32(TEST_DURATION_SECS)),
            stop,
            |chunk| {
                if last_emit.elapsed() >= LEVEL_EMIT_INTERVAL {
                    last_emit = Instant::now();
                    let stats = compute_level_stats(chunk);
                    let _ = tx.send(MicTestEvent::LiveLevel {
                        token,
                        stats,
                        elapsed_secs: Some(started.elapsed().as_secs_f32().min(TEST_DURATION_SECS)),
                    });
                    wake();
                }
            },
        )?;
        (out.endpoint_name, out.samples, TEST_DURATION_SECS)
    };

    let stats = compute_level_stats(&samples);
    let captured_secs = samples.len() as f32 / TARGET_SAMPLE_RATE as f32;
    if stop.load(Ordering::Acquire) {
        return Err("Prueba cancelada.".into());
    }
    let recording = Recording::new(&samples)?;
    let (transcription, transcription_error) = if stats.mean_abs >= AUDIBLE_LEVEL
        && !super::levels::is_partial_capture(captured_secs, requested_secs)
    {
        let _ = tx.send(MicTestEvent::Transcribing { token, stats });
        wake();
        match transcribe_with_vosk(&samples, stop) {
            Ok(text) => (text, None),
            Err(err) => (String::new(), Some(err)),
        }
    } else {
        (String::new(), None)
    };

    Ok(MicTestResult {
        microphone_name: microphone_name.to_string(),
        endpoint_name,
        stats,
        captured_secs,
        requested_secs,
        transcription,
        recording,
        transcription_error,
    })
}

fn capture_synthetic_pcm(
    path: &Path,
    token: u64,
    stop: &Arc<AtomicBool>,
    tx: &Sender<MicTestEvent>,
    wake: &(impl Fn() + Send),
) -> Result<Vec<i16>, String> {
    let samples = read_pcm_wav_16k_mono(path)?;
    let mut processed = 0usize;
    for chunk in samples.chunks(SYNTHETIC_CHUNK_SAMPLES) {
        if stop.load(Ordering::Acquire) {
            break;
        }
        processed += chunk.len();
        let stats = compute_level_stats(chunk);
        let elapsed = processed as f32 / TARGET_SAMPLE_RATE as f32;
        let _ = tx.send(MicTestEvent::LiveLevel {
            token,
            stats,
            elapsed_secs: Some(elapsed),
        });
        wake();
        thread::sleep(SYNTHETIC_CHUNK_DELAY);
    }
    Ok(samples)
}

fn transcribe_with_vosk(samples: &[i16], stop: &AtomicBool) -> Result<String, String> {
    let cfg = discover_stt_config().map_err(|e| e.status_message().to_string())?;
    let mut proc = SttProcess::spawn(&cfg)?;
    let mut pcm = pcm16_to_le_bytes(samples);
    // 1.5 s de silencio al final para que Vosk emita el endpoint final.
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
        if stop.load(Ordering::Acquire) {
            return Err("Prueba cancelada.".into());
        }
        if Instant::now() >= deadline {
            return Err("Vosk no terminó de transcribir la prueba a tiempo.".into());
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
            Ok(SttEvent::Closed) => break,
            Ok(SttEvent::Ready { .. }) => {}
            Err(crossbeam_channel::RecvTimeoutError::Timeout) => {}
            Err(crossbeam_channel::RecvTimeoutError::Disconnected) => break,
        }
    }
    if endpoints.is_empty() {
        Ok(last_partial)
    } else {
        Ok(endpoints.join(" "))
    }
}

pub fn load_preferred_microphone(db_path: &Path) -> Option<String> {
    let conn = Connection::open_with_flags(db_path, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY).ok()?;
    let value: Option<String> = conn
        .query_row(
            "SELECT value FROM app_settings WHERE key = ?1",
            params![PREFERRED_MICROPHONE_SETTING],
            |row| row.get(0),
        )
        .optional()
        .ok()
        .flatten();
    value.map(|v| v.trim().to_string()).filter(|v| !v.is_empty())
}

pub fn save_preferred_microphone(db_path: &Path, microphone_name: &str) -> Result<(), String> {
    let conn = Connection::open(db_path)
        .map_err(|e| format!("No se pudo abrir la base de datos: {e}"))?;
    conn.execute(
        "CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT)",
        [],
    )
    .map_err(|e| format!("No se pudo preparar app_settings: {e}"))?;
    conn.execute(
        "INSERT INTO app_settings (key, value) VALUES (?1, ?2) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        params![PREFERRED_MICROPHONE_SETTING, microphone_name],
    )
    .map_err(|e| format!("No se pudo guardar el micrófono preferido: {e}"))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preferred_microphone_roundtrips_in_sqlite() {
        let tmp = std::env::temp_dir().join(format!(
            "auditext_mic_pref_test_{}.db",
            std::process::id()
        ));
        let _ = std::fs::remove_file(&tmp);
        assert_eq!(load_preferred_microphone(&tmp), None);
        save_preferred_microphone(&tmp, "Micrófono USB Pro").unwrap();
        assert_eq!(
            load_preferred_microphone(&tmp).as_deref(),
            Some("Micrófono USB Pro")
        );
        save_preferred_microphone(&tmp, "Auriculares BT").unwrap();
        assert_eq!(
            load_preferred_microphone(&tmp).as_deref(),
            Some("Auriculares BT")
        );
        let _ = std::fs::remove_file(&tmp);
    }
}
