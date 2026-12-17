//! Detección de actividad de voz (VAD) por energía RMS para saltear silencios largos.

const FRAME_MS: usize = 30;
const RMS_THRESHOLD: f32 = 0.008;
// Evita pagar una ventana de inferencia nueva por pausas normales del habla.
const MIN_SILENCE_MS: usize = 1500;
const MIN_SPEECH_MS: usize = 200;
const PAD_BEFORE_MS: usize = 200;
const PAD_AFTER_MS: usize = 250;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SpeechChunk {
    pub start_sample: usize,
    pub end_sample: usize,
}

impl SpeechChunk {
    pub fn len_samples(self) -> usize {
        self.end_sample.saturating_sub(self.start_sample)
    }
}

/// Detecta regiones con voz en PCM f32 monoaural y devuelve rangos con relleno para no cortar sílabas.
pub fn detect_speech_chunks(samples: &[f32], sample_rate: u32) -> Vec<SpeechChunk> {
    if samples.is_empty() || sample_rate == 0 {
        return Vec::new();
    }
    let frame_len = ((sample_rate as usize) * FRAME_MS / 1000).max(1);
    let total_frames = samples.len().div_ceil(frame_len);
    let mut active = vec![false; total_frames];

    for (i, chunk) in samples.chunks(frame_len).enumerate() {
        let sum_sq: f32 = chunk.iter().map(|&s| s * s).sum();
        let rms = (sum_sq / chunk.len() as f32).sqrt();
        active[i] = rms >= RMS_THRESHOLD;
    }

    let max_gap_frames = MIN_SILENCE_MS / FRAME_MS;
    let min_speech_frames = (MIN_SPEECH_MS / FRAME_MS).max(1);
    let pad_before = (sample_rate as usize) * PAD_BEFORE_MS / 1000;
    let pad_after = (sample_rate as usize) * PAD_AFTER_MS / 1000;

    let mut raw_spans: Vec<(usize, usize)> = Vec::new();
    let mut idx = 0usize;
    while idx < total_frames {
        if !active[idx] {
            idx += 1;
            continue;
        }
        let start = idx;
        let mut end = idx + 1;
        let mut silence_run = 0usize;
        idx += 1;
        while idx < total_frames {
            if active[idx] {
                end = idx + 1;
                silence_run = 0;
            } else {
                silence_run += 1;
                if silence_run > max_gap_frames {
                    break;
                }
            }
            idx += 1;
        }
        if end - start >= min_speech_frames {
            raw_spans.push((start, end));
        }
    }

    let mut chunks: Vec<SpeechChunk> = Vec::with_capacity(raw_spans.len());
    for (start_f, end_f) in raw_spans {
        let start_sample = (start_f * frame_len).saturating_sub(pad_before);
        let end_sample = (end_f * frame_len + pad_after).min(samples.len());
        if let Some(last) = chunks.last_mut()
            && start_sample <= last.end_sample
        {
            last.end_sample = last.end_sample.max(end_sample);
        } else {
            chunks.push(SpeechChunk {
                start_sample,
                end_sample,
            });
        }
    }
    chunks
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tone(secs: f32, amp: f32) -> Vec<f32> {
        let n = (16_000.0 * secs) as usize;
        (0..n)
            .map(|i| amp * (2.0 * std::f32::consts::PI * 440.0 * i as f32 / 16_000.0).sin())
            .collect()
    }

    #[test]
    fn pure_silence_yields_no_chunks() {
        let samples = vec![0.0_f32; 16_000 * 3];
        assert!(detect_speech_chunks(&samples, 16_000).is_empty());
    }

    #[test]
    fn keeps_normal_pauses_in_one_inference_window() {
        let mut audio = tone(1.0, 0.1);
        audio.extend(vec![0.0_f32; 16_000]);
        audio.extend(tone(1.0, 0.1));

        assert_eq!(
            detect_speech_chunks(&audio, 16_000),
            vec![SpeechChunk { start_sample: 0, end_sample: audio.len() }]
        );
    }

    #[test]
    fn skips_long_silence_between_two_utterances() {
        let mut audio = vec![0.0_f32; 16_000 * 2];
        audio.extend(tone(1.0, 0.1));
        audio.extend(vec![0.0_f32; 16_000 * 2]);
        audio.extend(tone(1.0, 0.1));
        audio.extend(vec![0.0_f32; 16_000 * 2]);

        let chunks = detect_speech_chunks(&audio, 16_000);
        assert_eq!(chunks.len(), 2);
        assert!(chunks[0].start_sample >= 16_000);
        assert!(chunks[0].end_sample < 16_000 * 4);
        assert!(chunks[1].start_sample > 16_000 * 4);
    }
}
