//! Búsqueda léxica FTS5 y recorte de pasajes relevantes de la materia.

use std::cmp::Reverse;
use std::collections::{HashMap, HashSet};
use std::sync::OnceLock;

use regex::Regex;
use rusqlite::{Connection, params, params_from_iter};
use unicode_normalization::UnicodeNormalization;

use super::tokenize::tokenize;

pub const CANDIDATES: usize = 30;
const MAX_SLOTS: usize = 3;
const MIN_SLOT: usize = 240;
const MAX_TERMS: usize = 32;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Passage {
    pub id: i64,
    pub source_id: String,
    pub text: String,
}

fn word_regex() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"[^\W_]+").expect("valid word regex"))
}

fn is_negation(word: &str) -> bool {
    matches!(word, "no" | "not" | "non")
}

fn strip_flexion(term: &str) -> &str {
    for suffix in ["os", "as", "es", "o", "a", "s"] {
        if let Some(stem) = term.strip_suffix(suffix) {
            return stem;
        }
    }
    term
}

pub fn ranked_ids(conn: &Connection, match_expr: &str, limit: usize) -> rusqlite::Result<Vec<i64>> {
    let mut stmt = conn.prepare_cached(
        "SELECT rowid FROM chunk_fts WHERE chunk_fts MATCH ?1 ORDER BY rank, rowid LIMIT ?2",
    )?;
    let rows = stmt.query_map(params![match_expr, limit as i64], |row| row.get::<_, i64>(0))?;
    rows.collect()
}

fn doc_freq(conn: &Connection, term: &str) -> rusqlite::Result<i64> {
    let mut stmt = conn.prepare_cached("SELECT count(*) FROM chunk_fts WHERE chunk_fts MATCH ?1")?;
    let quoted = format!("\"{term}\"");
    stmt.query_row(params![quoted], |row| row.get::<_, i64>(0))
}

fn rare_conjunction(conn: &Connection, terms: &[String]) -> rusqlite::Result<Vec<i64>> {
    let mut present: Vec<(i64, &str)> = Vec::new();
    for term in terms {
        let df = doc_freq(conn, term)?;
        if df > 0 {
            present.push((df, term.as_str()));
        }
    }
    if present.len() < 2 {
        return Ok(Vec::new());
    }
    present.sort_by_key(|&(df, term)| (df, Reverse(term.len())));
    let rarest: Vec<&str> = present.into_iter().take(4).map(|(_, t)| t).collect();
    for (idx, left) in rarest.iter().enumerate() {
        for right in &rarest[idx + 1..] {
            let hits = ranked_ids(conn, &format!("\"{left}\" AND \"{right}\""), 6)?;
            if !hits.is_empty() {
                return Ok(hits);
            }
        }
    }
    Ok(Vec::new())
}

fn contrast_pairs(conn: &Connection, query: &str) -> rusqlite::Result<Vec<i64>> {
    let words: Vec<&str> = word_regex().find_iter(query).map(|m| m.as_str()).collect();
    let normalized: Vec<String> = words
        .iter()
        .map(|w| tokenize(w).into_iter().next().unwrap_or_default())
        .collect();
    let mut keys = Vec::new();

    for index in 1..normalized.len() {
        let term = &normalized[index];
        let modifier = words[index - 1].to_lowercase();
        if !is_negation(&modifier) || term.is_empty() {
            continue;
        }
        let positive = (0..normalized.len()).find(|&i| {
            normalized[i] == *term && (i == 0 || !is_negation(&words[i - 1].to_lowercase()))
        });
        let Some(positive) = positive else {
            continue;
        };
        let negated = format!("\"{modifier} {term}\"");
        let pos_hits = ranked_ids(conn, &format!("\"{term}\" NOT {negated}"), 3)?;
        let head = if positive > 0 {
            normalized[positive - 1].as_str()
        } else {
            ""
        };
        let contextual = if !head.is_empty() {
            ranked_ids(conn, &format!("\"{head} {modifier} {term}\""), 3)?
        } else {
            Vec::new()
        };
        let neg_hits = if !contextual.is_empty() {
            contextual
        } else {
            ranked_ids(conn, &negated, 3)?
        };
        for (&p, &n) in pos_hits.iter().zip(neg_hits.iter()) {
            keys.push(p);
            keys.push(n);
        }
        if pos_hits.len() > neg_hits.len() {
            keys.extend_from_slice(&pos_hits[neg_hits.len()..]);
        } else if neg_hits.len() > pos_hits.len() {
            keys.extend_from_slice(&neg_hits[pos_hits.len()..]);
        }
        break;
    }
    Ok(keys)
}

fn diversify_by_source(keys: &[i64], rows: &HashMap<i64, (String, String)>) -> Vec<i64> {
    let mut buckets: HashMap<&str, Vec<i64>> = HashMap::new();
    let mut order: Vec<&str> = Vec::new();
    for &key in keys {
        let source = rows[&key].0.as_str();
        if !buckets.contains_key(source) {
            order.push(source);
        }
        buckets.entry(source).or_default().push(key);
    }
    let mut diversified = Vec::with_capacity(keys.len());
    let mut level = 0usize;
    while diversified.len() < keys.len() {
        for &source in &order {
            let items = &buckets[source];
            if level < items.len() {
                diversified.push(items[level]);
            }
        }
        level += 1;
    }
    diversified
}

fn excerpt(text: &str, terms: &[String], limit: usize) -> String {
    let chars: Vec<char> = text.chars().collect();
    if chars.len() <= limit {
        return text.to_string();
    }
    // Keep 1:1 char alignment with `text` so folded positions index `chars` directly.
    let folded: String = text
        .to_lowercase()
        .chars()
        .map(|ch| ch.nfd().next().unwrap_or(ch))
        .collect();
    let mut min_pos: Option<usize> = None;
    let mut max_pos: Option<usize> = None;
    for term in terms {
        if let Some(byte_pos) = folded.find(term.as_str()) {
            let char_pos = folded[..byte_pos].chars().count();
            min_pos = Some(min_pos.map_or(char_pos, |m| m.min(char_pos)));
            max_pos = Some(max_pos.map_or(char_pos, |m| m.max(char_pos)));
        }
    }
    let (Some(lo), Some(hi)) = (min_pos, max_pos) else {
        return chars[..limit].iter().collect();
    };
    let center = (lo + hi) / 2;
    let start = center.saturating_sub(limit / 2).min(chars.len() - limit);
    chars[start..start + limit].iter().collect()
}

fn pack_context(
    conn: &Connection,
    keys: &[i64],
    budget: usize,
    terms: &[String],
) -> rusqlite::Result<Vec<Passage>> {
    if keys.is_empty() || budget == 0 {
        return Ok(Vec::new());
    }
    let marks = vec!["?"; keys.len()].join(",");
    let sql = format!("SELECT id, source_id, text FROM chunk WHERE id IN ({marks})");
    let mut stmt = conn.prepare(&sql)?;
    let mut rows: HashMap<i64, (String, String)> = HashMap::with_capacity(keys.len());
    let mapped = stmt.query_map(params_from_iter(keys.iter().copied()), |row| {
        Ok((row.get::<_, i64>(0)?, row.get::<_, String>(1)?, row.get::<_, String>(2)?))
    })?;
    for item in mapped {
        let (id, source_id, text) = item?;
        rows.insert(id, (source_id, text));
    }

    let present_keys: Vec<i64> = keys
        .iter()
        .copied()
        .filter(|k| rows.contains_key(k))
        .collect();
    let ordered = diversify_by_source(&present_keys, &rows);
    let slot_limit = if budget >= MIN_SLOT * MAX_SLOTS {
        (budget - 2 * (MAX_SLOTS - 1)) / MAX_SLOTS
    } else {
        budget
    };

    let mut selected = Vec::new();
    let mut seen_texts: HashSet<String> = HashSet::new();
    let mut remaining = budget as isize;
    for key in ordered {
        let (source_id, text) = &rows[&key];
        if !seen_texts.insert(text.clone()) {
            continue;
        }
        let limit = (remaining as usize).min(slot_limit);
        let piece = excerpt(text, terms, limit);
        let piece_len = piece.chars().count() as isize;
        selected.push(Passage {
            id: key,
            source_id: source_id.clone(),
            text: piece,
        });
        remaining -= piece_len + 2;
        if remaining <= 0 {
            break;
        }
    }
    Ok(selected)
}

pub fn retrieve_lexical(
    conn: &Connection,
    query: &str,
    budget: usize,
) -> rusqlite::Result<Vec<Passage>> {
    if budget == 0 {
        return Ok(Vec::new());
    }
    let query_slice: String = query.chars().take(budget).collect();
    let mut seen_terms = HashSet::new();
    let terms: Vec<String> = tokenize(&query_slice)
        .into_iter()
        .filter(|t| seen_terms.insert(t.clone()))
        .take(MAX_TERMS)
        .collect();
    if terms.is_empty() {
        return Ok(Vec::new());
    }

    let mut keys = contrast_pairs(conn, &query_slice)?;
    keys.extend(rare_conjunction(conn, &terms)?);
    let or_query = terms
        .iter()
        .map(|t| format!("\"{t}\""))
        .collect::<Vec<_>>()
        .join(" OR ");
    keys.extend(ranked_ids(conn, &or_query, CANDIDATES)?);

    if keys.is_empty() {
        let mut seen_prefixes = HashSet::new();
        let clauses: Vec<String> = terms
            .iter()
            .filter(|t| t.len() >= 5)
            .map(|t| strip_flexion(t))
            .filter(|p| p.len() >= 4 && seen_prefixes.insert(*p))
            .map(|p| format!("\"{p}\"*"))
            .collect();
        if !clauses.is_empty() {
            keys = ranked_ids(conn, &clauses.join(" OR "), CANDIDATES)?;
        }
    }

    let mut seen_keys = HashSet::new();
    let deduped: Vec<i64> = keys
        .into_iter()
        .filter(|k| seen_keys.insert(*k))
        .take(CANDIDATES)
        .collect();
    pack_context(conn, &deduped, budget, &terms)
}
