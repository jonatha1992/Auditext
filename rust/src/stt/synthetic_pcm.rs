//! Reproducción de audio PCM sintético desde archivo para pruebas sin micrófono.

use std::fs::File;
use std::io::Read;
use std::path::PathBuf;
use std::sync::Arc;
use std::thread;
use std::time::{Duration, Instant};

use crossbeam_channel::Sender;

use crate::audio::loopback::AudioControl;
use crate::audio::pcm::{CHUNK_SAMPLES, SilenceGate, pcm16_to_le_bytes};

const CHUNK_BYTES: usize = CHUNK_SAMPLES * 2;

fn strip_wav_header(raw: &[u8]) -> &[u8] {
    if raw.len() > 44 && &raw[0..4] == b"RIFF" && &raw[8..12] == b"WAVE" {
        let mut pos = 12usize;
        while pos + 8 <= raw.len() {
            let id = &raw[pos..pos + 4];
            let size = u32::from_le_bytes([raw[pos + 4], raw[pos + 5], raw[pos + 6], raw[pos + 7]])
                as usize;
            let data_start = pos + 8;
            if id == b"data" && data_start <= raw.len() {
                let data_end = (data_start + size).min(raw.len());
                return &raw[data_start..data_end];
            }
            pos = data_start.saturating_add(size);
        }
        return &raw[44..];
    }
    raw
}

pub(super) fn spawn_synthetic_pcm_feeder(
    path: PathBuf,
    duration_secs: Option<u64>,
    once: bool,
    control: Arc<AudioControl>,
    pcm_tx: Sender<Vec<u8>>,
) {
    spawn_pcm_feeder_inner(path, duration_secs, once, false, control, pcm_tx);
}

pub fn spawn_synthetic_pcm_once_and_close(
    path: PathBuf,
    duration_secs: Option<u64>,
    control: Arc<AudioControl>,
    pcm_tx: Sender<Vec<u8>>,
) {
    spawn_pcm_feeder_inner(path, duration_secs, true, true, control, pcm_tx);
}

fn spawn_pcm_feeder_inner(
    path: PathBuf,
    duration_secs: Option<u64>,
    once: bool,
    close_on_finish: bool,
    control: Arc<AudioControl>,
    pcm_tx: Sender<Vec<u8>>,
) {
    let _ = thread::Builder::new()
        .name("resolver-pcm-feeder".into())
        .spawn(move || {
            let Ok(mut file) = File::open(&path) else {
                return;
            };
            let mut raw = Vec::new();
            if file.read_to_end(&mut raw).is_err() || raw.len() < 2 {
                return;
            }
            let pcm_slice = strip_wav_header(&raw);
            let samples: Vec<i16> = pcm_slice
                .chunks_exact(2)
                .map(|b| i16::from_le_bytes([b[0], b[1]]))
                .collect();
            let silence_samples = if once { 16_000 * 2 } else { 16_000 };
            let silence_pad = vec![0i16; silence_samples];
            let mut loop_buf = Vec::with_capacity(samples.len() + silence_pad.len());
            loop_buf.extend_from_slice(&samples);
            loop_buf.extend_from_slice(&silence_pad);

            let chunk_period = Duration::from_millis(200);
            let deadline = duration_secs.map(|s| Instant::now() + Duration::from_secs(s));
            let mut gate = SilenceGate::default_speech();
            let mut cursor = 0usize;

            while !control.is_stopped() {
                if let Some(end) = deadline
                    && Instant::now() >= end
                {
                    break;
                }
                let slice_end = (cursor + CHUNK_SAMPLES).min(loop_buf.len());
                let slice = &loop_buf[cursor..slice_end];
                let finished_pass = slice_end >= loop_buf.len();
                cursor = if finished_pass { 0 } else { slice_end };

                if !control.is_paused() && slice.len() == CHUNK_SAMPLES {
                    let (forward, _rms) = gate.evaluate(slice);
                    if forward {
                        let bytes = pcm16_to_le_bytes(slice);
                        debug_assert_eq!(bytes.len(), CHUNK_BYTES);
                        let _ = pcm_tx.try_send(bytes);
                    }
                } else if control.is_paused() {
                    gate.reset();
                }
                if once && finished_pass {
                    break;
                }
                thread::sleep(chunk_period);
            }
            // Keep pcm_tx alive after a single pass: dropping it closes the STT
            // stdin, Vosk exits and the session cancels the in-flight answer.
            while once && !close_on_finish && !control.is_stopped() {
                thread::sleep(chunk_period);
            }
        });
}
