//! Decodificación de audio (MP3, WAV, M4A, FLAC, AAC) a PCM f32 16 kHz mono con symphonia.

use std::fs::File;
use std::path::Path;

use symphonia::core::audio::SampleBuffer;
use symphonia::core::codecs::DecoderOptions;
use symphonia::core::errors::Error as SymphoniaError;
use symphonia::core::formats::FormatOptions;
use symphonia::core::io::MediaSourceStream;
use symphonia::core::meta::MetadataOptions;
use symphonia::core::probe::Hint;

pub const TARGET_SAMPLE_RATE: u32 = 16_000;
pub const SUPPORTED_EXTENSIONS: &[&str] = &["mp3", "wav", "m4a", "flac", "aac", "mp4"];

pub struct DecodedAudio {
    pub samples: Vec<f32>,
    pub duration_secs: f64,
}

pub fn is_supported_audio(path: &Path) -> bool {
    path.extension()
        .and_then(|ext| ext.to_str())
        .is_some_and(|ext| {
            SUPPORTED_EXTENSIONS
                .iter()
                .any(|allowed| allowed.eq_ignore_ascii_case(ext))
        })
}

pub fn probe_duration_secs(path: &Path) -> Option<f64> {
    let file = File::open(path).ok()?;
    let mss = MediaSourceStream::new(Box::new(file), Default::default());
    let mut hint = Hint::new();
    if let Some(ext) = path.extension().and_then(|e| e.to_str()) {
        hint.with_extension(ext);
    }
    let probed = symphonia::default::get_probe()
        .format(
            &hint,
            mss,
            &FormatOptions::default(),
            &MetadataOptions::default(),
        )
        .ok()?;
    let track = probed.format.default_track()?;
    let rate = track.codec_params.sample_rate?;
    let frames = track.codec_params.n_frames?;
    if rate == 0 {
        return None;
    }
    Some(frames as f64 / rate as f64)
}

pub fn decode_audio_to_16k_mono(path: &Path) -> Result<DecodedAudio, String> {
    let file = File::open(path).map_err(|e| format!("No se pudo abrir {}: {e}", path.display()))?;
    let mss = MediaSourceStream::new(Box::new(file), Default::default());
    let mut hint = Hint::new();
    if let Some(ext) = path.extension().and_then(|e| e.to_str()) {
        hint.with_extension(ext);
    }
    let probed = symphonia::default::get_probe()
        .format(
            &hint,
            mss,
            &FormatOptions::default(),
            &MetadataOptions::default(),
        )
        .map_err(|e| format!("Formato de audio no soportado ({}): {e}", path.display()))?;
    let mut format = probed.format;
    let track = format
        .default_track()
        .ok_or_else(|| format!("El archivo no contiene pista de audio: {}", path.display()))?;
    let track_id = track.id;
    let sample_rate = track.codec_params.sample_rate.unwrap_or(TARGET_SAMPLE_RATE);
    let channels = track.codec_params.channels.map(|c| c.count()).unwrap_or(1);

    let mut decoder = symphonia::default::get_codecs()
        .make(&track.codec_params, &DecoderOptions::default())
        .map_err(|e| format!("No se pudo inicializar decodificador ({}): {e}", path.display()))?;

    let mut mono = Vec::new();
    loop {
        let packet = match format.next_packet() {
            Ok(p) => p,
            Err(SymphoniaError::IoError(_)) => break,
            Err(SymphoniaError::ResetRequired) => continue,
            Err(e) => return Err(format!("Error leyendo paquete de audio: {e}")),
        };
        if packet.track_id() != track_id {
            continue;
        }
        let decoded = match decoder.decode(&packet) {
            Ok(d) => d,
            Err(SymphoniaError::DecodeError(_)) => continue,
            Err(e) => return Err(format!("Error decodificando audio: {e}")),
        };
        let spec = *decoded.spec();
        let ch = spec.channels.count().max(channels).max(1);
        let mut buf = SampleBuffer::<f32>::new(decoded.capacity() as u64, spec);
        buf.copy_interleaved_ref(decoded);
        let samples = buf.samples();
        if ch == 1 {
            mono.extend_from_slice(samples);
        } else {
            for frame in samples.chunks_exact(ch) {
                let sum: f32 = frame.iter().sum();
                mono.push(sum / ch as f32);
            }
        }
    }

    let samples = resample_linear(&mono, sample_rate, TARGET_SAMPLE_RATE);
    let duration_secs = samples.len() as f64 / TARGET_SAMPLE_RATE as f64;
    Ok(DecodedAudio {
        samples,
        duration_secs,
    })
}

fn resample_linear(mono: &[f32], src_rate: u32, dst_rate: u32) -> Vec<f32> {
    if src_rate == dst_rate || src_rate == 0 || mono.is_empty() {
        return mono.to_vec();
    }
    let ratio = src_rate as f64 / dst_rate as f64;
    let out_len = ((mono.len() as f64) / ratio).floor() as usize;
    let mut out = Vec::with_capacity(out_len);
    for i in 0..out_len {
        let pos = i as f64 * ratio;
        let idx = pos as usize;
        let frac = (pos - idx as f64) as f32;
        let s0 = mono[idx];
        let s1 = mono.get(idx + 1).copied().unwrap_or(s0);
        out.push(s0 + (s1 - s0) * frac);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn linear_resample_halves_32k_to_16k() {
        let input = vec![0.0_f32; 3200];
        let out = resample_linear(&input, 32_000, 16_000);
        assert_eq!(out.len(), 1600);
    }

    #[test]
    fn supported_extensions_match_expected_formats() {
        assert!(is_supported_audio(Path::new("nota.mp3")));
        assert!(is_supported_audio(Path::new("nota.WAV")));
        assert!(is_supported_audio(Path::new("nota.m4a")));
        assert!(is_supported_audio(Path::new("nota.flac")));
        assert!(!is_supported_audio(Path::new("doc.txt")));
    }
}
