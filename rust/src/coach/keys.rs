//! Carga de `.env`, sanitización y rotación de pool de claves API.

use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::sync::Mutex;
use std::time::{Duration, Instant};

const KEY_LIMIT: usize = 20;

fn looks_like_placeholder(value: &str) -> bool {
    let low = value.to_ascii_lowercase();
    if low.starts_with("your")
        || low.starts_with("tu_")
        || low.starts_with("tu-")
        || low.starts_with('<')
    {
        return true;
    }
    [
        "api-key-here",
        "api_key_here",
        "xxxxxxxx",
        "changeme",
        "replace-me",
    ]
    .iter()
    .any(|marker| low.contains(marker))
}

pub fn sanitize_api_key(raw: &str) -> Option<String> {
    let cleaned = raw
        .trim()
        .trim_matches('\u{feff}')
        .trim()
        .trim_matches('"')
        .trim_matches('\'')
        .trim();
    if cleaned.is_empty() || looks_like_placeholder(cleaned) {
        return None;
    }
    Some(cleaned.to_string())
}

/// Parse a `.env` file into key/value pairs without logging or printing secrets.
pub fn load_dotenv_map(path: &Path) -> HashMap<String, String> {
    let mut map = HashMap::new();
    let Ok(raw) = std::fs::read_to_string(path) else {
        return map;
    };
    for line in raw.lines() {
        let trimmed = line.trim().trim_start_matches('\u{feff}');
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        let trimmed = trimmed.strip_prefix("export ").unwrap_or(trimmed).trim();
        let Some((k, v)) = trimmed.split_once('=') else {
            continue;
        };
        let key = k.trim();
        if key.is_empty() {
            continue;
        }
        let val = v
            .trim()
            .trim_matches('"')
            .trim_matches('\'')
            .trim();
        map.insert(key.to_string(), val.to_string());
    }
    map
}

pub fn collect_api_keys_with<F>(prefix: &str, mut lookup: F) -> Vec<String>
where
    F: FnMut(&str) -> Option<String>,
{
    let mut keys = Vec::new();
    let mut seen = HashSet::new();

    let mut add = |raw: Option<String>| {
        let Some(text) = raw else { return };
        for part in text.replace(';', ",").split(',') {
            if let Some(key) = sanitize_api_key(part)
                && seen.insert(key.clone())
            {
                keys.push(key);
            }
        }
    };

    add(lookup(&format!("{prefix}S")));
    add(lookup(prefix));
    for n in 1..=KEY_LIMIT {
        add(lookup(&format!("{prefix}{n}")));
        add(lookup(&format!("{prefix}_{n}")));
    }
    keys
}

pub fn collect_api_keys(prefix: &str, dotenv: Option<&HashMap<String, String>>) -> Vec<String> {
    collect_api_keys_with(prefix, |name| {
        std::env::var(name)
            .ok()
            .filter(|v| !v.trim().is_empty())
            .or_else(|| dotenv.and_then(|m| m.get(name).cloned()))
    })
}

pub struct KeyPool {
    name: String,
    keys: Vec<String>,
    unavailable_until: Mutex<HashMap<String, Instant>>,
}

impl KeyPool {
    pub fn new(name: impl Into<String>, keys: Vec<String>) -> Self {
        Self {
            name: name.into(),
            keys,
            unavailable_until: Mutex::new(HashMap::new()),
        }
    }

    pub fn is_configured(&self) -> bool {
        !self.keys.is_empty()
    }

    pub fn count(&self) -> usize {
        self.keys.len()
    }

    pub fn available(&self) -> Vec<String> {
        let now = Instant::now();
        let mut guard = self
            .unavailable_until
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        guard.retain(|_, deadline| *deadline > now);
        self.keys
            .iter()
            .filter(|k| !guard.contains_key(k.as_str()))
            .cloned()
            .collect()
    }

    pub fn time_until_available(&self) -> Duration {
        if self.keys.is_empty() {
            return Duration::ZERO;
        }
        let now = Instant::now();
        let mut guard = self
            .unavailable_until
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        guard.retain(|_, deadline| *deadline > now);
        if self.keys.iter().any(|k| !guard.contains_key(k.as_str())) {
            return Duration::ZERO;
        }
        guard
            .values()
            .min()
            .map(|d| d.saturating_duration_since(now))
            .unwrap_or(Duration::ZERO)
    }

    /// Safe human label (never exposes the key material).
    pub fn label(&self, key: &str) -> String {
        let total = self.count();
        match self.keys.iter().position(|k| k == key) {
            Some(idx) => format!("{} {}/{total}", self.name, idx + 1),
            None => format!("{} 0/{total}", self.name),
        }
    }

    pub fn mark_unavailable(&self, key: &str, cooldown: Duration) {
        let mut guard = self
            .unavailable_until
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        guard.insert(key.to_string(), Instant::now() + cooldown);
    }

    pub fn clear_cooldown(&self, key: &str) {
        let mut guard = self
            .unavailable_until
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        guard.remove(key);
    }
}
