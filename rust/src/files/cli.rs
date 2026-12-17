//! Modo CLI headless `--transcribe-file <ruta>` para tests y benchmarks.

use std::path::Path;
use std::sync::Arc;
use std::sync::atomic::AtomicBool;
use std::time::Instant;

use serde::Serialize;

use crate::history::database_path;

use super::TranscribeOptions;
use super::config::discover_whisper_model;
use super::engine::WhisperEngine;
use super::storage::save_file_transcription;

#[derive(Serialize)]
struct CliMetrics {
    file: String,
    model: String,
    load_s: f64,
    decode_s: f64,
    transcribe_s: f64,
    elapsed_s: f64,
    duration_s: f64,
    speech_s: f64,
    rtf: f64,
    peak_ram_mb: f64,
    segments: usize,
    use_vad: bool,
    saved_db: bool,
    plain_text: String,
}

pub fn run_headless_transcribe(path: &Path, use_vad: bool, save_db: bool) -> i32 {
    let model_path = match discover_whisper_model() {
        Ok(p) => p,
        Err(err) => {
            eprintln!("[archivos] {err}");
            return 2;
        }
    };
    let t_load = Instant::now();
    let engine = match WhisperEngine::load(&model_path) {
        Ok(e) => e,
        Err(err) => {
            eprintln!("[archivos] {err}");
            return 2;
        }
    };
    let load_s = round3(t_load.elapsed().as_secs_f64());

    let opts = TranscribeOptions {
        use_vad,
        ..TranscribeOptions::default()
    };
    let cancel = Arc::new(AtomicBool::new(false));
    let progress: Arc<dyn Fn(f32) + Send + Sync> = Arc::new(|_| {});
    let res = match engine.transcribe_file(path, &opts, cancel, progress) {
        Ok(r) => r,
        Err(err) => {
            eprintln!("[archivos] {err}");
            return 3;
        }
    };

    let saved_db = if save_db && !res.formatted_text.trim().is_empty() {
        match save_file_transcription(&database_path(), &res) {
            Ok(()) => true,
            Err(err) => {
                eprintln!("[archivos] Error guardando en SQLite: {err}");
                false
            }
        }
    } else {
        false
    };

    let elapsed_s = round3(res.decode_secs + res.transcribe_secs);
    let rtf = if res.duration_secs > 0.0 {
        (elapsed_s / res.duration_secs * 10_000.0).round() / 10_000.0
    } else {
        0.0
    };
    let metrics = CliMetrics {
        file: res.file_name.clone(),
        model: model_path
            .file_name()
            .and_then(|s| s.to_str())
            .unwrap_or("unknown")
            .to_owned(),
        load_s,
        decode_s: round3(res.decode_secs),
        transcribe_s: round3(res.transcribe_secs),
        elapsed_s,
        duration_s: (res.duration_secs * 100.0).round() / 100.0,
        speech_s: (res.speech_secs * 100.0).round() / 100.0,
        rtf,
        peak_ram_mb: peak_ram_mb(),
        segments: res.segments.len(),
        use_vad,
        saved_db,
        plain_text: res.plain_text.clone(),
    };

    println!("{}", res.formatted_text);
    if let Ok(json) = serde_json::to_string(&metrics) {
        println!("METRICS_JSON={json}");
    }
    0
}

fn round3(v: f64) -> f64 {
    (v * 1000.0).round() / 1000.0
}

#[cfg(target_os = "windows")]
fn peak_ram_mb() -> f64 {
    use windows::Win32::System::ProcessStatus::{
        K32GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS,
    };
    use windows::Win32::System::Threading::GetCurrentProcess;

    // SAFETY: estructura POD inicializada en cero y tamaño exacto en `cb`.
    unsafe {
        let mut counters = PROCESS_MEMORY_COUNTERS::default();
        let size = std::mem::size_of::<PROCESS_MEMORY_COUNTERS>() as u32;
        counters.cb = size;
        if K32GetProcessMemoryInfo(GetCurrentProcess(), &mut counters, size).as_bool() {
            (counters.PeakWorkingSetSize as f64 / (1024.0 * 1024.0) * 10.0).round() / 10.0
        } else {
            -1.0
        }
    }
}

#[cfg(not(target_os = "windows"))]
fn peak_ram_mb() -> f64 {
    -1.0
}
