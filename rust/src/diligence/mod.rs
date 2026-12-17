mod metadata;
pub mod parity;
pub mod report;
pub mod rules;

pub use metadata::{load_paths, scan_folder};

use std::path::PathBuf;

use crate::files::TranscriptSegment;

const BASE: [&str; 5] = ["Dirección", "Origen", "Destino", "Inicio", "Fin"];
const CELL: [&str; 9] = ["Tecnología", "Calle", "Número", "Localidad", "Provincia", "Latitud", "Longitud", "Azimuth", "Radio Cobertura"];

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Outcome {
    Negative,
    Irrelevant,
    Transcribe,
}

impl Outcome {
    pub const ALL: [Self; 3] = [Self::Negative, Self::Irrelevant, Self::Transcribe];

    pub fn label(self) -> &'static str {
        match self {
            Self::Negative => "Negativo",
            Self::Irrelevant => "Irrelevante",
            Self::Transcribe => "Transcribir",
        }
    }
}

#[derive(Default, Clone)]
pub struct Header {
    pub previous: String,
    pub elevated: String,
    pub produced: String,
    pub subscriber: String,
    pub cd: String,
    pub date: String,
}

#[derive(Clone)]
pub struct Turn {
    pub segment: TranscriptSegment,
    pub speaker_b: bool,
}

#[derive(Clone)]
pub struct Event {
    pub path: PathBuf,
    pub base: [String; 5],
    pub cell: Option<[String; 9]>,
    pub has_sidecar: bool,
    pub duration: f64,
    pub outcome: Outcome,
    pub names: [String; 2],
    pub transcript: String,
    pub turns: Vec<Turn>,
}

impl Event {
    pub fn filename(&self) -> &str {
        self.path.file_name().and_then(|s| s.to_str()).unwrap_or_default()
    }

    pub fn analysis_text(&self) -> String {
        if self.turns.is_empty() {
            return self.transcript.clone();
        }
        self.turns.iter().filter_map(|turn| {
            let text = turn.segment.text.trim();
            (!text.is_empty()).then(|| format!("{}: {text}", if turn.speaker_b { 'B' } else { 'A' }))
        }).collect::<Vec<_>>().join("\n")
    }
}

#[cfg(test)]
mod tests;
