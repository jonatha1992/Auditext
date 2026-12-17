use std::path::PathBuf;
use std::time::Instant;

use crate::live::buffer::TranscriptBuffer;
use crate::live::storage::{LiveSessionRecord, save_transcript};

pub(super) fn session_name(kind: &str, role: &str) -> String {
    if role.trim().is_empty() {
        kind.to_owned()
    } else {
        format!("{kind} - {}", role.trim())
    }
}

pub(crate) struct Transcript {
    buffer: TranscriptBuffer,
    started: Instant,
    name: String,
}

impl Transcript {
    pub fn new(kind: &str, role: &str) -> Result<Self, String> {
        Ok(Self {
            buffer: TranscriptBuffer::new().map_err(|err| format!("No se pudo abrir la transcripción: {err}"))?,
            started: Instant::now(),
            name: session_name(kind, role),
        })
    }

    pub fn append(&mut self, text: &str) -> Result<(), String> {
        self.buffer.push_paragraph(text).map_err(|err| format!("No se pudo registrar el texto: {err}"))
    }

    pub fn has_text(&self) -> bool {
        !self.buffer.is_empty()
    }

    pub fn save(&mut self) -> Result<(), String> {
        let text = self.buffer.read_full_text(false)
            .map_err(|err| format!("No se pudo leer la transcripción: {err}"))?;
        save_transcript(&crate::history::database_path(), &LiveSessionRecord {
            file_name: self.name.clone(),
            duration_secs: self.started.elapsed().as_secs(),
            transcription: text,
            language: "es".into(),
            save_txt: false,
            output_dir: PathBuf::new(),
        }, "entrevista-rust:")?;
        Ok(())
    }
}
