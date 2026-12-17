//! Buffer acotado en memoria para transcripción en vivo con volcado a disco.

use std::fs::{self, File, OpenOptions};
use std::io::{self, BufWriter, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

pub const MAX_VISIBLE_BYTES: usize = 64 * 1024;

static NEXT_SPOOL_ID: AtomicU64 = AtomicU64::new(1);

pub struct TranscriptBuffer {
    visible: String,
    partial: String,
    confirmed_words: usize,
    max_visible_bytes: usize,
    truncated: bool,
    spool_path: PathBuf,
    writer: Option<BufWriter<File>>,
}

impl TranscriptBuffer {
    pub fn new() -> io::Result<Self> {
        let id = NEXT_SPOOL_ID.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!(
            "auditext-live-{}-{id}.spool.txt",
            std::process::id()
        ));
        Self::with_limit(path, MAX_VISIBLE_BYTES)
    }

    pub fn with_limit(spool_path: PathBuf, max_visible_bytes: usize) -> io::Result<Self> {
        let writer = create_spool(&spool_path)?;
        Ok(Self {
            visible: String::new(),
            partial: String::new(),
            confirmed_words: 0,
            max_visible_bytes: max_visible_bytes.max(16),
            truncated: false,
            spool_path,
            writer: Some(writer),
        })
    }

    pub fn push_final(&mut self, text: &str) -> io::Result<()> {
        let clean = normalize_segment(text);
        self.push(&clean, " ")
    }

    pub(crate) fn push_paragraph(&mut self, text: &str) -> io::Result<()> {
        self.push(text.trim(), "\n\n")
    }

    fn push(&mut self, clean: &str, separator: &str) -> io::Result<()> {
        self.partial.clear();
        if clean.is_empty() {
            return Ok(());
        }
        let needs_sep = !self.visible.is_empty() || self.truncated;
        if let Some(writer) = self.writer.as_mut() {
            if needs_sep {
                writer.write_all(separator.as_bytes())?;
            }
            writer.write_all(clean.as_bytes())?;
        }
        if needs_sep && !self.visible.is_empty() {
            self.visible.push_str(separator);
        }
        self.visible.push_str(clean);
        self.confirmed_words += count_words(clean);
        self.trim_visible();
        Ok(())
    }

    pub fn set_partial(&mut self, text: &str) {
        self.partial = normalize_segment(text);
    }

    pub fn clear_partial(&mut self) {
        self.partial.clear();
    }

    pub fn visible_text(&self) -> &str {
        &self.visible
    }

    pub fn partial_text(&self) -> &str {
        &self.partial
    }

    pub fn is_truncated(&self) -> bool {
        self.truncated
    }

    pub fn word_count(&self) -> usize {
        self.confirmed_words + count_words(&self.partial)
    }

    pub fn is_empty(&self) -> bool {
        self.confirmed_words == 0 && self.partial.is_empty()
    }

    pub fn read_full_text(&mut self, include_partial: bool) -> io::Result<String> {
        if let Some(writer) = self.writer.as_mut() {
            writer.flush()?;
        }
        let mut full = fs::read_to_string(&self.spool_path)?;
        if include_partial && !self.partial.is_empty() {
            if !full.is_empty() {
                full.push(' ');
            }
            full.push_str(&self.partial);
        }
        Ok(full)
    }

    pub fn clear(&mut self) -> io::Result<()> {
        self.visible.clear();
        self.partial.clear();
        self.confirmed_words = 0;
        self.truncated = false;
        self.writer = Some(create_spool(&self.spool_path)?);
        Ok(())
    }

    fn trim_visible(&mut self) {
        if self.visible.len() <= self.max_visible_bytes {
            return;
        }
        let excess = self.visible.len() - self.max_visible_bytes;
        let mut cut = excess;
        while cut < self.visible.len() && !self.visible.is_char_boundary(cut) {
            cut += 1;
        }
        if let Some(rel_space) = self.visible[cut..].find(' ') {
            let after_space = cut + rel_space + 1;
            if after_space < self.visible.len() {
                cut = after_space;
            }
        }
        self.visible.drain(..cut);
        self.truncated = true;
    }
}

impl Drop for TranscriptBuffer {
    fn drop(&mut self) {
        self.writer.take();
        let _ = fs::remove_file(&self.spool_path);
    }
}

fn create_spool(path: &Path) -> io::Result<BufWriter<File>> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let file = OpenOptions::new()
        .create(true)
        .write(true)
        .truncate(true)
        .open(path)?;
    Ok(BufWriter::new(file))
}

fn normalize_segment(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn count_words(text: &str) -> usize {
    text.split_whitespace().count()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bounds_visible_memory_while_preserving_full_spool_on_disk() {
        let spool = std::env::temp_dir().join(format!(
            "auditext-live-buf-test-{}.txt",
            std::process::id()
        ));
        let mut buf = TranscriptBuffer::with_limit(spool.clone(), 40).unwrap();
        for i in 1..=10 {
            buf.push_final(&format!("oración número {i} con acento")).unwrap();
        }
        assert!(buf.is_truncated());
        assert!(buf.visible_text().len() <= 40);
        assert_eq!(buf.word_count(), 50);

        let full = buf.read_full_text(false).unwrap();
        assert!(full.starts_with("oración número 1 con acento"));
        assert!(full.ends_with("oración número 10 con acento"));
        assert_eq!(full.split_whitespace().count(), 50);

        drop(buf);
        assert!(!spool.exists(), "el archivo temporal de spool debe borrarse en Drop");
    }

    #[test]
    fn partial_updates_count_without_duplicating_on_final() {
        let mut buf = TranscriptBuffer::new().unwrap();
        buf.set_partial("hola   mundo");
        assert_eq!(buf.partial_text(), "hola mundo");
        assert_eq!(buf.word_count(), 2);
        assert!(!buf.is_empty());

        buf.push_final("hola mundo completo").unwrap();
        assert!(buf.partial_text().is_empty());
        assert_eq!(buf.word_count(), 3);
        assert_eq!(buf.read_full_text(false).unwrap(), "hola mundo completo");

        buf.set_partial("cola final");
        assert_eq!(
            buf.read_full_text(true).unwrap(),
            "hola mundo completo cola final"
        );

        buf.clear().unwrap();
        assert!(buf.is_empty());
        assert_eq!(buf.word_count(), 0);
        assert_eq!(buf.read_full_text(true).unwrap(), "");
    }
}
