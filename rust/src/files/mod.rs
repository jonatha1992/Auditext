//! Motor de transcripción de archivos offline con whisper-rs, symphonia y VAD.

pub mod cli;
pub mod config;
pub mod decode;
pub mod engine;
pub mod storage;
pub mod vad;
pub mod worker;

use std::path::PathBuf;

#[derive(Debug, Clone, PartialEq)]
pub struct TranscriptSegment {
    pub start_secs: f64,
    pub end_secs: f64,
    pub text: String,
}

#[derive(Debug, Clone)]
pub struct FileTranscriptionResult {
    pub path: PathBuf,
    pub file_name: String,
    pub duration_secs: f64,
    pub decode_secs: f64,
    pub transcribe_secs: f64,
    pub speech_secs: f64,
    pub language: String,
    pub segments: Vec<TranscriptSegment>,
    pub formatted_text: String,
    pub plain_text: String,
}

#[derive(Debug, Clone)]
pub struct TranscribeOptions {
    pub language: Option<String>,
    pub translate: bool,
    pub timestamps: bool,
    pub use_vad: bool,
    pub threads: i32,
    pub beam_size: i32,
}

impl Default for TranscribeOptions {
    fn default() -> Self {
        Self {
            language: Some("es".to_owned()),
            translate: false,
            timestamps: true,
            use_vad: true,
            threads: config::whisper_threads(),
            beam_size: 1,
        }
    }
}

/// Formatea segundos como `MM:SS` o `H:MM:SS` para duraciones >= 1 hora (paridad Python).
pub fn format_time(seconds: f64) -> String {
    let total = seconds.max(0.0).floor() as u64;
    let hours = total / 3600;
    let mins = (total % 3600) / 60;
    let secs = total % 60;
    if hours > 0 {
        format!("{hours}:{mins:02}:{secs:02}")
    } else {
        format!("{mins:02}:{secs:02}")
    }
}

pub fn format_segments(segments: &[TranscriptSegment], with_timestamps: bool) -> String {
    let mut lines = Vec::with_capacity(segments.len());
    for seg in segments {
        let text = seg.text.trim();
        if text.is_empty() {
            continue;
        }
        if with_timestamps {
            lines.push(format!(
                "[{} - {}] {text}",
                format_time(seg.start_secs),
                format_time(seg.end_secs)
            ));
        } else {
            lines.push(text.to_owned());
        }
    }
    if with_timestamps {
        lines.join("\n")
    } else {
        lines.join(" ")
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::export::{text_to_srt, text_to_vtt};

    #[test]
    fn format_time_matches_python_parity() {
        assert_eq!(format_time(0.0), "00:00");
        assert_eq!(format_time(65.9), "01:05");
        assert_eq!(format_time(3661.0), "1:01:01");
    }

    #[test]
    fn formatted_timestamps_roundtrip_with_export_srt_and_vtt() {
        let segments = vec![
            TranscriptSegment {
                start_secs: 0.0,
                end_secs: 4.5,
                text: "Hola mundo.".into(),
            },
            TranscriptSegment {
                start_secs: 5.0,
                end_secs: 11.2,
                text: "Segunda línea.".into(),
            },
        ];
        let formatted = format_segments(&segments, true);
        assert_eq!(formatted, "[00:00 - 00:04] Hola mundo.\n[00:05 - 00:11] Segunda línea.");
        let srt = text_to_srt(&formatted);
        assert!(srt.contains("00:00:00,000 --> 00:00:04,000"));
        assert!(srt.contains("Segunda línea."));
        let vtt = text_to_vtt(&formatted);
        assert!(vtt.starts_with("WEBVTT"));
        assert!(vtt.contains("00:00:05.000 --> 00:00:11.000"));
    }
}
