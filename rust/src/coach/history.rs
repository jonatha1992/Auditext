//! Buffer circular de historial reciente de conversación para el coach.

use std::collections::VecDeque;

pub const DEFAULT_HISTORY_CAPACITY: usize = 12;
pub const DEFAULT_PROMPT_HISTORY_TURNS: usize = 4;

#[derive(Debug, Clone)]
pub struct HistoryBuffer {
    entries: VecDeque<String>,
    capacity: usize,
}

impl Default for HistoryBuffer {
    fn default() -> Self {
        Self::new(DEFAULT_HISTORY_CAPACITY)
    }
}

impl HistoryBuffer {
    pub fn new(capacity: usize) -> Self {
        let cap = capacity.max(1);
        Self {
            entries: VecDeque::with_capacity(cap),
            capacity: cap,
        }
    }

    pub fn push_interlocutor(&mut self, utterance: &str) {
        let clean = utterance.trim();
        if !clean.is_empty() {
            self.push_raw(format!("INTERLOCUTOR: {clean}"));
        }
    }

    pub fn push_assistant(&mut self, answer_plain: &str) {
        let clean = answer_plain.trim();
        if !clean.is_empty() {
            self.push_raw(format!("ASISTENTE: {clean}"));
        }
    }

    fn push_raw(&mut self, entry: String) {
        if self.entries.len() == self.capacity {
            self.entries.pop_front();
        }
        self.entries.push_back(entry);
    }

    #[cfg(test)]
    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn format_recent(&self, max_entries: usize) -> String {
        if self.entries.is_empty() || max_entries == 0 {
            return String::new();
        }
        let start = self.entries.len().saturating_sub(max_entries);
        let mut out = String::new();
        for (idx, item) in self.entries.iter().skip(start).enumerate() {
            if idx > 0 {
                out.push('\n');
            }
            out.push_str(item);
        }
        out
    }
}
