//! Decodificación de muestras a f32 mono y remuestreo lineal a PCM 16 kHz.

pub const TARGET_SAMPLE_RATE: u32 = 16_000;
pub const CHUNK_SAMPLES: usize = 3_200;
pub const SILENCE_RMS_THRESHOLD: f32 = 0.002;
pub const DEFAULT_HANGOVER_CHUNKS: usize = 8;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SampleFormat {
    F32,
    I16,
    I32,
}

/// Decodifica PCM intercalado en el formato nativo de WASAPI a mono f32 en [-1.0, 1.0].
pub fn decode_to_mono_f32(
    raw: &[u8],
    channels: u16,
    format: SampleFormat,
    out: &mut Vec<f32>,
) {
    out.clear();
    let ch = usize::from(channels);
    if ch == 0 {
        return;
    }
    let bytes_per_sample = match format {
        SampleFormat::F32 | SampleFormat::I32 => 4,
        SampleFormat::I16 => 2,
    };
    let frame_bytes = ch * bytes_per_sample;
    let frames = raw.len() / frame_bytes;
    out.reserve(frames);
    let inv_ch = 1.0 / (ch as f32);

    for frame in raw.chunks_exact(frame_bytes) {
        let mut sum = 0.0f32;
        match format {
            SampleFormat::F32 => {
                for sample in frame.chunks_exact(4) {
                    let val = f32::from_le_bytes([sample[0], sample[1], sample[2], sample[3]]);
                    if val.is_finite() {
                        sum += val;
                    }
                }
            }
            SampleFormat::I16 => {
                for sample in frame.chunks_exact(2) {
                    let val = i16::from_le_bytes([sample[0], sample[1]]);
                    sum += (val as f32) / 32_768.0;
                }
            }
            SampleFormat::I32 => {
                for sample in frame.chunks_exact(4) {
                    let val = i32::from_le_bytes([sample[0], sample[1], sample[2], sample[3]]);
                    sum += (val as f32) / 2_147_483_648.0;
                }
            }
        }
        out.push((sum * inv_ch).clamp(-1.0, 1.0));
    }
}

/// Resampleador lineal por streaming que conserva fase entre bloques.
pub struct LinearResampler {
    step: f64,
    pos: f64,
    prev_sample: Option<f32>,
}

impl LinearResampler {
    pub fn new(src_rate: u32, dst_rate: u32) -> Self {
        assert!(src_rate > 0 && dst_rate > 0, "frecuencia de muestreo inválida");
        Self {
            step: (src_rate as f64) / (dst_rate as f64),
            pos: 0.0,
            prev_sample: None,
        }
    }

    pub fn reset(&mut self) {
        self.pos = 0.0;
        self.prev_sample = None;
    }

    pub fn process(&mut self, input: &[f32], out: &mut Vec<i16>) {
        if input.is_empty() {
            return;
        }
        if (self.step - 1.0).abs() < 1e-9 {
            out.reserve(input.len());
            for &s in input {
                out.push(f32_to_i16(s));
            }
            self.prev_sample = input.last().copied();
            return;
        }

        let last_idx = (input.len() - 1) as f64;
        while self.pos <= last_idx {
            let sample = if self.pos < 0.0 {
                let prev = self.prev_sample.unwrap_or(input[0]);
                let frac = (self.pos + 1.0) as f32;
                prev + (input[0] - prev) * frac
            } else {
                let idx = self.pos.floor() as usize;
                let frac = (self.pos - (idx as f64)) as f32;
                let s0 = input[idx];
                let s1 = input.get(idx + 1).copied().unwrap_or(s0);
                s0 + (s1 - s0) * frac
            };
            out.push(f32_to_i16(sample));
            self.pos += self.step;
        }

        self.pos -= input.len() as f64;
        self.prev_sample = input.last().copied();
    }
}

#[inline]
fn f32_to_i16(sample: f32) -> i16 {
    (sample.clamp(-1.0, 1.0) * 32_767.0).round() as i16
}

pub fn rms_i16(samples: &[i16]) -> f32 {
    if samples.is_empty() {
        return 0.0;
    }
    let sum_sq: f64 = samples
        .iter()
        .map(|&s| {
            let n = (s as f64) / 32_768.0;
            n * n
        })
        .sum();
    (sum_sq / (samples.len() as f64)).sqrt() as f32
}

pub fn pcm16_to_le_bytes(samples: &[i16]) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(samples.len() * 2);
    for &s in samples {
        bytes.extend_from_slice(&s.to_le_bytes());
    }
    bytes
}

/// Descarta bloques silenciosos sin gastar CPU en STT, preservando una cola
/// corta tras la voz para que Vosk pueda emitir `endpoint`.
pub struct SilenceGate {
    threshold: f32,
    hangover_chunks: usize,
    remaining_hangover: usize,
}

impl SilenceGate {
    pub fn new(threshold: f32, hangover_chunks: usize) -> Self {
        Self {
            threshold,
            hangover_chunks,
            remaining_hangover: 0,
        }
    }

    pub fn default_speech() -> Self {
        Self::new(SILENCE_RMS_THRESHOLD, DEFAULT_HANGOVER_CHUNKS)
    }

    pub fn reset(&mut self) {
        self.remaining_hangover = 0;
    }

    pub fn is_hangover_active(&self) -> bool {
        self.remaining_hangover > 0
    }

    /// Evalúa un bloque PCM16 y devuelve `(enviar, rms)`.
    pub fn evaluate(&mut self, samples: &[i16]) -> (bool, f32) {
        let rms = rms_i16(samples);
        if rms >= self.threshold {
            self.remaining_hangover = self.hangover_chunks;
            (true, rms)
        } else if self.remaining_hangover > 0 {
            self.remaining_hangover -= 1;
            (true, rms)
        } else {
            (false, rms)
        }
    }
}

#[cfg(test)]
mod tests {
    use std::f32::consts::TAU;

    use super::*;

    #[test]
    fn downsamples_48k_stereo_f32_to_16k_mono_i16() {
        let src_rate = 48_000u32;
        let frames = 48_000usize;
        let mut raw = Vec::with_capacity(frames * 2 * 4);
        for i in 0..frames {
            let t = (i as f32) / (src_rate as f32);
            let sample = (TAU * 440.0 * t).sin() * 0.5;
            raw.extend_from_slice(&sample.to_le_bytes());
            raw.extend_from_slice(&sample.to_le_bytes());
        }

        let mut mono = Vec::new();
        decode_to_mono_f32(&raw, 2, SampleFormat::F32, &mut mono);
        assert_eq!(mono.len(), frames);

        let mut resampler = LinearResampler::new(src_rate, TARGET_SAMPLE_RATE);
        let mut pcm = Vec::new();
        resampler.process(&mono, &mut pcm);

        assert_eq!(pcm.len(), 16_000);
        let rms = rms_i16(&pcm);
        let expected_rms = 0.5 / 2.0f32.sqrt();
        assert!((rms - expected_rms).abs() < 0.01, "rms={rms}");
    }

    #[test]
    fn resampler_preserves_continuity_across_chunk_boundaries() {
        let src_rate = 44_100u32;
        let frames = 4_410usize;
        let input: Vec<f32> = (0..frames)
            .map(|i| (TAU * 300.0 * (i as f32) / (src_rate as f32)).sin() * 0.6)
            .collect();

        let mut single = LinearResampler::new(src_rate, TARGET_SAMPLE_RATE);
        let mut out_single = Vec::new();
        single.process(&input, &mut out_single);

        let mut chunked = LinearResampler::new(src_rate, TARGET_SAMPLE_RATE);
        let mut out_chunked = Vec::new();
        for slice in input.chunks(441) {
            chunked.process(slice, &mut out_chunked);
        }

        assert_eq!(out_single.len(), out_chunked.len());
        for (a, b) in out_single.iter().zip(out_chunked.iter()) {
            assert!((i32::from(*a) - i32::from(*b)).abs() <= 1);
        }
    }

    #[test]
    fn decodes_i16_stereo_to_mono() {
        let mut raw = Vec::new();
        raw.extend_from_slice(&16_000i16.to_le_bytes());
        raw.extend_from_slice(&(-8_000i16).to_le_bytes());
        let mut mono = Vec::new();
        decode_to_mono_f32(&raw, 2, SampleFormat::I16, &mut mono);
        assert_eq!(mono.len(), 1);
        assert!((mono[0] - (4_000.0 / 32_768.0)).abs() < 1e-4);
    }

    #[test]
    fn silence_gate_drops_idle_silence_and_keeps_hangover() {
        let mut gate = SilenceGate::new(0.01, 2);
        let silence = vec![0i16; CHUNK_SAMPLES];
        let speech = vec![4_000i16; CHUNK_SAMPLES];

        assert!(!gate.evaluate(&silence).0);
        assert!(gate.evaluate(&speech).0);
        assert!(gate.evaluate(&silence).0);
        assert!(gate.evaluate(&silence).0);
        assert!(!gate.evaluate(&silence).0);
    }
}
