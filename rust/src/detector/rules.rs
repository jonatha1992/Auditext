//! Reglas de extracción, canonicalización e intención de preguntas.

use super::elliptical::{expand_elliptical_prompt, is_dangling_question_end};
use super::patterns::*;
use super::spoken_metrics::{
    is_temporal_transition, normalize_spoken_ml_question, permissive_exam_prompt,
};

#[derive(Debug, Clone, PartialEq)]
pub struct QuestionInterpretation {
    pub question: String,
    pub normalized: String,
    pub confidence: f64,
    pub reasons: Vec<String>,
    pub intent: String,
}

impl QuestionInterpretation {
    pub fn empty(normalized: String, reasons: Vec<String>) -> Self {
        Self {
            question: String::new(),
            normalized,
            confidence: 0.0,
            reasons,
            intent: String::new(),
        }
    }

    pub fn is_accepted(&self) -> bool {
        !self.question.is_empty()
    }
}

fn strip_leading_discourse(text: &str) -> String {
    let mut clean = text.to_string();
    for _ in 0..4 {
        let stripped = LEADING_DISCOURSE.replace(&clean, "");
        if stripped.as_ref() == clean {
            break;
        }
        clean = stripped.into_owned();
    }
    clean
}

fn has_incompatible_script(text: &str) -> bool {
    INCOMPATIBLE_SCRIPT.is_match(text)
}

fn char_tail(s: &str, max_chars: usize) -> &str {
    let total = s.chars().count();
    if total <= max_chars {
        return s;
    }
    let start = s
        .char_indices()
        .nth(total - max_chars)
        .map_or(0, |(idx, _)| idx);
    &s[start..]
}

fn char_head(s: &str, max_chars: usize) -> &str {
    match s.char_indices().nth(max_chars) {
        Some((idx, _)) => &s[..idx],
        None => s,
    }
}

fn char_tail_byte_start(s: &str, max_chars: usize) -> usize {
    let total = s.chars().count();
    if total <= max_chars {
        return 0;
    }
    s.char_indices()
        .nth(total - max_chars)
        .map_or(0, |(idx, _)| idx)
}

fn split_sentences(text: &str) -> Vec<&str> {
    let mut parts = Vec::new();
    let mut last = 0usize;
    for m in SENTENCE_SPLIT.find_iter(text).flatten() {
        parts.push(&text[last..m.start()]);
        last = m.end();
    }
    parts.push(&text[last..]);
    parts
}

pub fn extract_question_candidate(text: &str) -> String {
    let clean = WHITESPACE_RUN.replace_all(text, " ").trim().to_string();
    if SHORT_CONTEXTUAL_QUESTION.is_match(&clean) && !has_incompatible_script(&clean) {
        return clean;
    }
    if clean.chars().count() < 12 {
        return String::new();
    }
    if let Some(last_open) = clean.rfind('¿') {
        let slice = &clean[last_open..];
        if let Some(caps) = COORDINATED_OBJECT_QUESTION.captures(slice) {
            let full = caps.get(0).map_or("", |m| m.as_str());
            let main = caps.get(1).map_or("", |m| m.as_str());
            let continuation = caps.get(2).map_or("", |m| m.as_str());
            let main_q = format!("{main}?");
            if !LEADING_CONFIRMATION_TAG.is_match(&main_q)
                && !is_dangling_question_end(main)
                && !has_incompatible_script(full)
            {
                return format!("{main} y {continuation}");
            }
        }
    }

    let closed_questions: Vec<regex::Match<'_>> = CLOSED_QUESTION.find_iter(&clean).collect();
    if closed_questions.len() >= 2 {
        let previous_match = closed_questions[closed_questions.len() - 2];
        let latest_match = closed_questions[closed_questions.len() - 1];
        let previous = previous_match.as_str();
        let latest = latest_match.as_str();
        let gap = &clean[previous_match.end()..latest_match.start()];
        if gap.trim().is_empty() && !has_incompatible_script(&format!("{previous}{latest}")) {
            return format!("{} {}", previous.trim(), latest.trim());
        }
    }

    let mut clean = clean;
    let mut had_leading_confirmation = false;
    loop {
        let without_leading = LEADING_CONFIRMATION_TAG.replace(&clean, "");
        if without_leading.as_ref() == clean {
            break;
        }
        had_leading_confirmation = true;
        clean = without_leading.trim().to_string();
    }
    clean = TRAILING_CONFIRMATION_TAG
        .replace(&clean, "")
        .trim()
        .to_string();
    if clean.chars().count() < 12 {
        return String::new();
    }

    let tail_start = char_tail_byte_start(&clean, 600);
    if TERMINAL_CONTEXT_COMMAND.is_match(&clean[tail_start..]) && !has_incompatible_script(&clean) {
        let stripped = strip_leading_discourse(&clean);
        return char_tail(&stripped, 600).to_string();
    }

    if let Some(last_open) = clean.rfind('¿') {
        let tail = &clean[last_open..];
        if let Some(closed) = CLOSED_QUESTION_8.find(tail) {
            if let Ok(Some(m)) = EXAMPLE_FOLLOW_UP.find_from_pos(tail, closed.end())
                && m.start() == closed.end()
            {
                return tail.to_string();
            }
            let follow_up = tail[closed.end()..].trim();
            if follow_up.chars().count() >= 12 && starts_like_request(follow_up) {
                return char_head(tail, 600).trim().to_string();
            }
            return closed.as_str().trim().to_string();
        }
        if tail.chars().count() >= 12 {
            return char_head(tail, 600).trim().to_string();
        }
    }

    let sentences: Vec<&str> = split_sentences(&clean)
        .into_iter()
        .filter(|part| !part.trim().is_empty())
        .map(|part| part.trim_matches(|c: char| matches!(c, ' ' | '-' | '–' | '—')))
        .collect();
    for (index, sentence) in sentences.iter().copied().enumerate().rev() {
        if is_temporal_transition(sentence) && !sentence.ends_with('?') {
            continue;
        }
        let candidate = strip_leading_discourse(sentence);
        if has_incompatible_script(&candidate) {
            continue;
        }
        let is_explanatory = EXPLANATORY_LEAD.is_match(&candidate);
        let mut embedded_q = if is_explanatory {
            None
        } else {
            EMBEDDED_QUESTION.find(&candidate)
        };
        if let Some(eq) = embedded_q
            && FEEDBACK_CONTEXT.is_match(&candidate[..eq.start()])
        {
            embedded_q = None;
        }
        let mut qualifies = candidate.ends_with('?')
            || QUESTION_START.is_match(&candidate)
            || INDIRECT_COMMAND_START.is_match(&candidate)
            || POLITE_REQUEST.is_match(&candidate)
            || EMBEDDED_COMMAND.is_match(&candidate)
            || embedded_q.is_some();
        if had_leading_confirmation && !candidate.ends_with('?') {
            qualifies = ORAL_COMMAND_START.is_match(&candidate);
        }
        if candidate.chars().count() >= 12 && qualifies {
            if let Some(previous) = index.checked_sub(1).map(|i| strip_leading_discourse(sentences[i]))
                && previous.chars().count() >= 12
                && (previous.ends_with('?') || starts_like_request(&previous))
                && !has_incompatible_script(&previous)
            {
                let joiner = if previous.ends_with(['?', '.', '!']) { " " } else { ". " };
                return char_tail(&format!("{previous}{joiner}{candidate}"), 600).to_string();
            }
            return char_tail(&candidate, 600).to_string();
        }
    }
    String::new()
}

/// Una segunda consigna pegada a la pregunta ("¿Qué pasa si...? Explicá...") se responde junto.
fn starts_like_request(sentence: &str) -> bool {
    QUESTION_START.is_match(sentence)
        || INDIRECT_COMMAND_START.is_match(sentence)
        || POLITE_REQUEST.is_match(sentence)
}

pub fn canonical_question(text: &str) -> String {
    let collapsed = WHITESPACE_RUN.replace_all(text, " ");
    let mut clean = collapsed
        .trim()
        .trim_end_matches(['.', '!', '?'])
        .trim()
        .trim_start_matches('¿')
        .trim()
        .to_string();
    clean = CANONICAL_DIFF_FIX
        .replace_all(&clean, "${1} hay entre")
        .into_owned();
    if CANONICAL_DIFF_PREFIX.is_match(&clean) {
        clean = format!("Cuál es la {clean}");
    }
    if EXAMPLE_FOLLOW_UP.is_match(&clean).unwrap_or(false) {
        return format!("¿{clean}");
    }
    if clean.is_empty() {
        String::new()
    } else {
        format!("¿{clean}?")
    }
}

pub fn infer_question_intent(text: &str) -> String {
    let clean = text.to_lowercase();
    for (intent, pattern) in INTENT_PATTERNS.iter() {
        if pattern.is_match(&clean) {
            return (*intent).to_string();
        }
    }
    "question".to_string()
}

pub fn interpret_question_candidate(
    text: &str,
    material: &str,
    permissive: bool,
) -> QuestionInterpretation {
    let raw = WHITESPACE_RUN.replace_all(text, " ").trim().to_string();
    if raw.is_empty() || has_incompatible_script(&raw) {
        return QuestionInterpretation::empty(raw, Vec::new());
    }

    let mut normalized = raw;
    let mut reasons = Vec::new();

    let repaired = REPAIR_DIA_RAMA.replace_all(&normalized, "diagrama");
    let repaired = REPAIR_DIA_GRAMA.replace_all(&repaired, "diagrama");
    if repaired.as_ref() != normalized {
        normalized = repaired.into_owned();
        reasons.push("diagrama".to_string());
    }

    let repaired = REPAIR_USO_Y.replace_all(&normalized, "casos de uso y");
    if repaired.as_ref() != normalized {
        normalized = repaired.into_owned();
        reasons.push("uso_y".to_string());
    }

    let repaired = REPAIR_CAS_USO.replace_all(&normalized, "caso de uso");
    if repaired.as_ref() != normalized {
        normalized = repaired.into_owned();
        reasons.push("caso_de_uso".to_string());
    }

    if FORK_JOIN_CUE.is_match(&normalized) {
        let repaired = REPAIR_FORK.replace_all(&normalized, "fork");
        if repaired.as_ref() != normalized {
            normalized = repaired.into_owned();
            reasons.push("fork_join".to_string());
        }
    }

    if ACADEMIC_CUE.is_match(&normalized) {
        let repaired = REPAIR_EH_QUE.replace_all(&normalized, "qué ");
        if repaired.as_ref() != normalized {
            normalized = repaired.into_owned();
            reasons.push("interrogativo".to_string());
        }
    }

    if let Some(caps) = MULTIPART_CASE.captures(&normalized) {
        let context = caps.get(1).map_or("", |m| m.as_str());
        let request = caps.get(2).map_or("", |m| m.as_str());
        let constraint = caps.get(3).map_or("", |m| m.as_str());
        normalized = format!("¿{context}, qué {request}, {constraint}?");
        reasons.push("contexto_consigna_restriccion".to_string());
    }

    let (ml_normalized, ml_reasons) = normalize_spoken_ml_question(&normalized, material);
    normalized = ml_normalized;
    reasons.extend(ml_reasons);

    let mut candidate = extract_question_candidate(&normalized);
    if candidate.is_empty() {
        let elliptical = strip_leading_discourse(&normalized);
        let elliptical = elliptical.trim_end_matches(['.', '!', '?', ' ']);
        if let Some(expanded) = expand_elliptical_prompt(elliptical) {
            candidate = expanded.clone();
            normalized = expanded;
            reasons.push("consigna_eliptica".to_string());
        }
    }
    if !candidate.is_empty()
        && candidate.split_whitespace().count() > 2
        && is_dangling_question_end(candidate.trim_end_matches(['.', '!', '?', ' ', '…']))
    {
        return QuestionInterpretation::empty(normalized, reasons);
    }
    if candidate.is_empty() {
        if !permissive {
            return QuestionInterpretation::empty(normalized, reasons);
        }
        let perm = permissive_exam_prompt(&normalized);
        if perm.is_empty() {
            return QuestionInterpretation::empty(normalized, reasons);
        }
        candidate = perm.clone();
        normalized = perm;
        reasons.push("senal_oral".to_string());
    }

    let confidence = if reasons.is_empty() { 1.0 } else { 0.9 };
    if reasons.is_empty() {
        reasons.push("directa".to_string());
    }
    let intent = infer_question_intent(&candidate);
    let question = canonical_question(&candidate);
    QuestionInterpretation {
        question,
        normalized,
        confidence,
        reasons,
        intent,
    }
}

pub fn looks_actionable_question(text: &str) -> bool {
    let clean = text.trim();
    if clean.split_whitespace().count() < 6 || is_dangling_question_end(clean) {
        return false;
    }
    interpret_question_candidate(clean, "", false).is_accepted()
}

pub fn looks_complete_question(text: &str) -> bool {
    let clean = text.trim();
    if clean.chars().count() < 12 || !(clean.ends_with('?') || clean.ends_with('.') || clean.ends_with('!')) {
        return false;
    }
    interpret_question_candidate(clean, "", false).is_accepted()
}
