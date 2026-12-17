//! Normalización sin tildes, tokenización y selección de contexto por presupuesto.

use std::collections::{HashMap, HashSet};

use unicode_normalization::UnicodeNormalization;
use unicode_normalization::char::is_combining_mark;

const MIN_TOKEN_LEN: usize = 3;
const BM25_K1: f64 = 1.5;
const BM25_B: f64 = 0.75;

// Sorted for binary_search. Kept identical to Python's temario_index._STOPWORDS
// (including 'también' with accent so 'tambien' is not filtered after NFD stripping).
const STOPWORDS: &[&str] = &[
    "a", "about", "after", "al", "algo", "alguna", "algunas", "alguno", "algunos", "all", "also",
    "am", "an", "and", "ante", "antes", "any", "are", "as", "at", "be", "been", "being", "but",
    "by", "can", "como", "con", "contra", "could", "cual", "cuales", "cuando", "de", "del",
    "desde", "did", "do", "does", "doing", "donde", "done", "dos", "el", "ella", "ellas", "ellos",
    "en", "entre", "era", "eran", "es", "esa", "esas", "ese", "eso", "esos", "esta", "estan",
    "estas", "este", "esto", "estos", "for", "from", "ha", "hace", "hacia", "had", "han", "has",
    "hasta", "have", "hay", "he", "her", "here", "hers", "him", "his", "how", "i", "if", "in",
    "into", "is", "it", "its", "la", "las", "le", "les", "lo", "los", "mas", "me", "mi", "might",
    "mis", "mucho", "must", "muy", "my", "nada", "ni", "no", "nor", "nos", "nosotros", "not",
    "o", "of", "on", "once", "only", "or", "os", "other", "otra", "otro", "our", "out", "over",
    "own", "para", "pero", "poco", "por", "porque", "que", "quien", "quienes", "same", "se", "ser",
    "shall", "she", "should", "si", "sin", "so", "sobre", "some", "son", "su", "such", "sus",
    "también", "tanto", "te", "than", "that", "the", "their", "them", "then", "there", "these",
    "they", "this", "those", "tiene", "tienen", "to", "todo", "todos", "too", "tu", "tus", "un",
    "una", "under", "uno", "unos", "until", "up", "us", "usted", "ustedes", "va", "vamos",
    "ver", "very", "was", "we", "were", "what", "when", "where", "which", "while", "who",
    "whom", "why", "will", "with", "would", "y", "ya", "you", "your",
];

pub fn normalize(text: &str) -> String {
    text.to_lowercase()
        .nfd()
        .filter(|ch| !is_combining_mark(*ch))
        .collect()
}

pub fn tokenize(text: &str) -> Vec<String> {
    let normalized = normalize(text);
    let mut tokens = Vec::new();
    let mut start: Option<usize> = None;

    for (idx, ch) in normalized.char_indices() {
        let is_tok = ch.is_ascii_lowercase() || ch.is_ascii_digit();
        match (start, is_tok) {
            (None, true) => start = Some(idx),
            (Some(s), false) => {
                push_if_valid(&normalized[s..idx], &mut tokens);
                start = None;
            }
            _ => {}
        }
    }
    if let Some(s) = start {
        push_if_valid(&normalized[s..], &mut tokens);
    }
    tokens
}

fn push_if_valid(tok: &str, out: &mut Vec<String>) {
    if tok.len() >= MIN_TOKEN_LEN && STOPWORDS.binary_search(&tok).is_err() {
        out.push(tok.to_string());
    }
}

struct Section {
    heading: String,
    body: String,
    tokens: Vec<String>,
}

impl Section {
    fn render(&self) -> String {
        if self.heading.is_empty() {
            return self.body.clone();
        }
        format!("{}\n{}", self.heading, self.body).trim().to_string()
    }
}

fn parse_heading(line: &str) -> Option<(usize, &str)> {
    let hashes = line.bytes().take_while(|&b| b == b'#').count();
    if !(1..=6).contains(&hashes) {
        return None;
    }
    let rest = &line[hashes..];
    if !rest.starts_with(|c: char| c.is_whitespace()) {
        return None;
    }
    let title = rest.trim();
    if title.is_empty() {
        None
    } else {
        Some((hashes, title))
    }
}

fn split_sections(context: &str) -> Vec<Section> {
    let text = context.trim();
    if text.is_empty() {
        return Vec::new();
    }
    let lines: Vec<&str> = text.lines().collect();
    if !lines.iter().any(|l| parse_heading(l).is_some()) {
        return split_paragraphs(text);
    }

    let mut sections = Vec::new();
    let mut trail: Vec<String> = Vec::new();
    let mut current: Vec<&str> = Vec::new();
    let mut heading = String::new();

    let flush = |sections: &mut Vec<Section>, heading: &str, current: &[&str]| {
        let body = current.join("\n").trim().to_string();
        if !body.is_empty() || !heading.is_empty() {
            sections.push(Section {
                heading: heading.to_string(),
                body,
                tokens: Vec::new(),
            });
        }
    };

    for line in lines {
        if let Some((level, title)) = parse_heading(line) {
            flush(&mut sections, &heading, &current);
            trail.truncate(level - 1);
            trail.push(title.to_string());
            heading = trail.join(" > ");
            current.clear();
        } else {
            current.push(line);
        }
    }
    flush(&mut sections, &heading, &current);
    sections
}

fn split_paragraphs(text: &str) -> Vec<Section> {
    let mut sections = Vec::new();
    let mut buf = Vec::new();
    for line in text.lines() {
        if line.trim().is_empty() {
            if !buf.is_empty() {
                let body = buf.join("\n").trim().to_string();
                if !body.is_empty() {
                    sections.push(Section {
                        heading: String::new(),
                        body,
                        tokens: Vec::new(),
                    });
                }
                buf.clear();
            }
        } else {
            buf.push(line);
        }
    }
    if !buf.is_empty() {
        let body = buf.join("\n").trim().to_string();
        if !body.is_empty() {
            sections.push(Section {
                heading: String::new(),
                body,
                tokens: Vec::new(),
            });
        }
    }
    sections
}

fn score_sections(sections: &[Section], query_tokens: &[String]) -> Vec<f64> {
    let total = sections.len() as f64;
    let avg_len: f64 = sections.iter().map(|s| s.tokens.len()).sum::<usize>() as f64 / total;
    let unique_terms: HashSet<&str> = query_tokens.iter().map(String::as_str).collect();

    let mut doc_freq: HashMap<&str, f64> = HashMap::with_capacity(unique_terms.len());
    for &term in &unique_terms {
        let df = sections
            .iter()
            .filter(|s| s.tokens.iter().any(|t| t == term))
            .count() as f64;
        doc_freq.insert(term, df);
    }

    sections
        .iter()
        .map(|section| {
            let length = section.tokens.len().max(1) as f64;
            let mut score = 0.0;
            for &term in &unique_terms {
                let freq = section.tokens.iter().filter(|t| t.as_str() == term).count() as f64;
                if freq == 0.0 {
                    continue;
                }
                let df = doc_freq[term];
                let idf = (1.0 + (total - df + 0.5) / (df + 0.5)).ln();
                let norm = BM25_K1 * (1.0 - BM25_B + BM25_B * length / avg_len);
                score += idf * (freq * (BM25_K1 + 1.0)) / (freq + norm);
            }
            score
        })
        .collect()
}

pub fn select_context(context: &str, query: &str, max_chars: usize) -> String {
    let text = context.trim();
    if text.chars().count() <= max_chars {
        return text.to_string();
    }
    let query_tokens = tokenize(query);
    let mut sections = split_sections(text);
    if query_tokens.is_empty() || sections.is_empty() {
        return head_truncate(text, max_chars);
    }
    for section in &mut sections {
        section.tokens = tokenize(&section.render());
    }
    let scores = score_sections(&sections, &query_tokens);
    let mut ranked: Vec<usize> = scores
        .iter()
        .enumerate()
        .filter_map(|(i, &s)| (s > 0.0).then_some(i))
        .collect();
    ranked.sort_by(|&a, &b| scores[b].total_cmp(&scores[a]));
    if ranked.is_empty() {
        return head_truncate(text, max_chars);
    }

    let mut picked = Vec::new();
    let mut used = 0usize;
    for &idx in &ranked {
        let rendered = sections[idx].render();
        let cost = rendered.chars().count() + 2;
        if used + cost > max_chars {
            continue;
        }
        picked.push(idx);
        used += cost;
    }
    if picked.is_empty() {
        return head_truncate(&sections[ranked[0]].render(), max_chars);
    }
    picked.sort_unstable();
    picked
        .into_iter()
        .map(|i| sections[i].render())
        .collect::<Vec<_>>()
        .join("\n\n")
}

fn head_truncate(text: &str, max_chars: usize) -> String {
    if text.chars().count() <= max_chars {
        return text.to_string();
    }
    let cut: String = text.chars().take(max_chars).collect();
    format!("{} […]", cut.trim_end())
}
