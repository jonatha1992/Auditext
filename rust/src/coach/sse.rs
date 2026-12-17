//! Parser incremental de eventos Server-Sent Events (SSE).

use serde_json::Value;

#[derive(Debug, Default)]
pub struct SseParser {
    pending: Vec<u8>,
    done: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SseItem {
    Delta(String),
    Done,
}

impl SseParser {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn is_done(&self) -> bool {
        self.done
    }

    /// Feed raw bytes from an HTTP chunk and return all parsed SSE delta items.
    pub fn push_bytes(&mut self, bytes: &[u8]) -> Result<Vec<SseItem>, String> {
        if self.done {
            return Ok(Vec::new());
        }
        self.pending.extend_from_slice(bytes);
        let mut items = Vec::new();
        while let Some(pos) = self.pending.iter().position(|&b| b == b'\n') {
            let line_bytes: Vec<u8> = self.pending.drain(..=pos).collect();
            if let Some(item) = self.parse_line(&line_bytes)? {
                let is_done = matches!(item, SseItem::Done);
                items.push(item);
                if is_done {
                    self.done = true;
                    break;
                }
            }
        }
        Ok(items)
    }

    /// Flush any trailing line left without a final newline when the stream closes.
    pub fn finish(&mut self) -> Result<Vec<SseItem>, String> {
        if self.done || self.pending.is_empty() {
            return Ok(Vec::new());
        }
        let tail = std::mem::take(&mut self.pending);
        let mut items = Vec::new();
        if let Some(item) = self.parse_line(&tail)? {
            if matches!(item, SseItem::Done) {
                self.done = true;
            }
            items.push(item);
        }
        Ok(items)
    }

    fn parse_line(&self, raw: &[u8]) -> Result<Option<SseItem>, String> {
        let line = String::from_utf8_lossy(raw);
        let trimmed = line.trim();
        let Some(rest) = trimmed.strip_prefix("data:") else {
            return Ok(None);
        };
        let data = rest.trim();
        if data.is_empty() {
            return Ok(None);
        }
        if data == "[DONE]" {
            return Ok(Some(SseItem::Done));
        }
        let parsed: Value =
            serde_json::from_str(data).map_err(|e| format!("JSON SSE inválido: {e}"))?;
        let piece = parsed
            .get("choices")
            .and_then(Value::as_array)
            .and_then(|arr| arr.first())
            .and_then(|c| c.get("delta"))
            .and_then(|d| d.get("content"))
            .and_then(Value::as_str)
            .unwrap_or("");
        if piece.is_empty() {
            return Ok(None);
        }
        Ok(Some(SseItem::Delta(piece.to_string())))
    }
}
