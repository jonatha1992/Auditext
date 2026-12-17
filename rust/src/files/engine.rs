//! Motor whisper-rs reutilizable con progreso, cancelación y segmentos con marcas de tiempo.

use std::ffi::c_void;
use std::path::Path;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Instant;

use whisper_rs::{FullParams, SamplingStrategy, WhisperContext, WhisperContextParameters};
use whisper_rs::whisper_rs_sys::{whisper_context, whisper_state};

use super::decode::{TARGET_SAMPLE_RATE, decode_audio_to_16k_mono};
use super::vad::{SpeechChunk, detect_speech_chunks};
use super::{FileTranscriptionResult, TranscribeOptions, TranscriptSegment, format_segments};

unsafe extern "C" fn is_cancelled(data: *mut c_void) -> bool {
    unsafe { &*data.cast::<AtomicBool>() }.load(Ordering::Relaxed)
}

unsafe extern "C" fn report_progress(
    _: *mut whisper_context,
    _: *mut whisper_state,
    percent: i32,
    data: *mut c_void,
) {
    let callback = unsafe { *data.cast::<&dyn Fn(i32)>() };
    callback(percent);
}

pub struct WhisperEngine {
    ctx: WhisperContext,
}

impl WhisperEngine {
    pub fn load(model_path: &Path) -> Result<Self, String> {
        let path_str = model_path
            .to_str()
            .ok_or_else(|| "La ruta del modelo Whisper no es UTF-8 válido.".to_owned())?;
        let ctx = WhisperContext::new_with_params(path_str, WhisperContextParameters::default())
            .map_err(|e| format!("No se pudo cargar el modelo Whisper: {e}"))?;
        Ok(Self { ctx })
    }

    pub fn transcribe_file(
        &self,
        path: &Path,
        opts: &TranscribeOptions,
        cancel: Arc<AtomicBool>,
        progress_cb: Arc<dyn Fn(f32) + Send + Sync>,
    ) -> Result<FileTranscriptionResult, String> {
        if cancel.load(Ordering::Relaxed) {
            return Err("Transcripción cancelada.".to_owned());
        }
        let t_dec = Instant::now();
        let decoded = decode_audio_to_16k_mono(path)?;
        let decode_secs = t_dec.elapsed().as_secs_f64();
        progress_cb(0.05);

        let chunks = if opts.use_vad {
            detect_speech_chunks(&decoded.samples, TARGET_SAMPLE_RATE)
        } else if decoded.samples.is_empty() {
            Vec::new()
        } else {
            vec![SpeechChunk {
                start_sample: 0,
                end_sample: decoded.samples.len(),
            }]
        };

        let speech_samples: usize = chunks.iter().map(|c| c.len_samples()).sum();
        let speech_secs = speech_samples as f64 / TARGET_SAMPLE_RATE as f64;
        let t_tr = Instant::now();
        let mut segments = Vec::new();

        if !chunks.is_empty() {
            let mut state = self
                .ctx
                .create_state()
                .map_err(|e| format!("Error creando estado Whisper: {e}"))?;
            let mut processed_samples = 0usize;

            for chunk in &chunks {
                if cancel.load(Ordering::Relaxed) {
                    return Err("Transcripción cancelada.".to_owned());
                }
                let slice = &decoded.samples[chunk.start_sample..chunk.end_sample];
                let offset_secs = chunk.start_sample as f64 / TARGET_SAMPLE_RATE as f64;
                let chunk_len = chunk.len_samples().max(1);
                let base_done = processed_samples;
                let total_speech = speech_samples.max(1);

                let strategy = if opts.beam_size > 1 {
                    SamplingStrategy::BeamSearch {
                        beam_size: opts.beam_size,
                        patience: -1.0,
                    }
                } else {
                    SamplingStrategy::Greedy { best_of: 1 }
                };
                let mut params = FullParams::new(strategy);
                params.set_n_threads(opts.threads.max(1));
                params.set_language(opts.language.as_deref());
                params.set_translate(opts.translate);
                params.set_print_special(false);
                params.set_print_progress(false);
                params.set_print_realtime(false);
                params.set_print_timestamps(false);

                let on_progress = |pct: i32| {
                    let chunk_frac = (pct.clamp(0, 100) as f32) / 100.0;
                    let overall = (base_done as f32 + chunk_frac * chunk_len as f32)
                        / total_speech as f32;
                    progress_cb(0.05 + overall.clamp(0.0, 1.0) * 0.95);
                };
                let on_progress: &dyn Fn(i32) = &on_progress;
                // whisper-rs 0.16 boxes y convierte mal el abort callback seguro.
                // Los datos prestados siguen vivos durante la llamada síncrona a full.
                unsafe {
                    params.set_progress_callback(Some(report_progress));
                    params.set_progress_callback_user_data((&raw const on_progress).cast_mut().cast());
                    params.set_abort_callback(Some(is_cancelled));
                    params.set_abort_callback_user_data(Arc::as_ptr(&cancel).cast_mut().cast());
                }

                state
                    .full(params, slice)
                    .map_err(|e| format!("Error transcribiendo {}: {e}", path.display()))?;
                if cancel.load(Ordering::Relaxed) {
                    return Err("Transcripción cancelada.".to_owned());
                }

                for seg in state.as_iter() {
                    let text = seg.to_str().unwrap_or_default().trim().to_owned();
                    if text.is_empty() {
                        continue;
                    }
                    let start_secs = offset_secs + (seg.start_timestamp().max(0) as f64 / 100.0);
                    let end_secs = offset_secs + (seg.end_timestamp().max(0) as f64 / 100.0);
                    segments.push(TranscriptSegment {
                        start_secs,
                        end_secs: end_secs.max(start_secs),
                        text,
                    });
                }
                processed_samples += chunk.len_samples();
                let frac = 0.05 + (processed_samples as f32 / total_speech as f32) * 0.95;
                progress_cb(frac.clamp(0.05, 1.0));
            }
        }

        progress_cb(1.0);
        let transcribe_secs = t_tr.elapsed().as_secs_f64();
        let file_name = path
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("audio")
            .to_owned();
        let formatted_text = format_segments(&segments, opts.timestamps);
        let plain_text = format_segments(&segments, false);

        Ok(FileTranscriptionResult {
            path: path.to_path_buf(),
            file_name,
            duration_secs: decoded.duration_secs,
            decode_secs,
            transcribe_secs,
            speech_secs,
            language: opts.language.clone().unwrap_or_else(|| "auto".to_owned()),
            segments,
            formatted_text,
            plain_text,
        })
    }
}
