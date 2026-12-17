//! Parseo de respuestas del coach, marcas **clave** y limpieza para voz.

use std::sync::OnceLock;

use regex::{Captures, Regex};
use serde_json::Value;

#[cfg(test)]
pub const MAX_KEYWORDS: usize = 3;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CoachAssist {
    pub pregunta_es: String,
    pub answer_plain: String,
    pub answer_marked: String,
    pub details_plain: String,
    pub details_marked: String,
    pub ideas_clave: Vec<String>,
    pub provider: String,
    pub partial: bool,
}

struct ParserRegexes {
    assist_line: Regex,
    latex_wrapper: Regex,
    latex_fraction: Regex,
    latex_sqrt: Regex,
    latex_operators: Regex,
    math_delims: Regex,
    latex_leftover: Regex,
    braces: Regex,
    md_marks: Regex,
    multi_space: Regex,
    example_markers: Regex,
    json_fence: Regex,
}

fn regexes() -> &'static ParserRegexes {
    static RE: OnceLock<ParserRegexes> = OnceLock::new();
    RE.get_or_init(|| ParserRegexes {
        assist_line: Regex::new(r"^\s*([RAPI])\s*[:：]\s*(.*)$").unwrap(),
        latex_wrapper: Regex::new(
            r"\\(?:text|textbf|textit|mathrm|mathit|mathbf|operatorname)\s*\{([^{}]*)\}",
        )
        .unwrap(),
        latex_fraction: Regex::new(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}").unwrap(),
        latex_sqrt: Regex::new(r"\\sqrt\s*\{([^{}]*)\}").unwrap(),
        // Longest operators first so \le does not consume the prefix of \leq.
        latex_operators: Regex::new(
            r"\\times|\\equiv|\\infty|\\cdot|\\div|\\leq|\\geq|\\neq|\\mid|\\le|\\ge|\\pm|\\in",
        )
        .unwrap(),
        math_delims: Regex::new(r"\$\$?|\\[()\[\]]|\\\\").unwrap(),
        latex_leftover: Regex::new(r"\\([a-zA-Z]+)").unwrap(),
        braces: Regex::new(r"[{}]" ).unwrap(),
        md_marks: Regex::new(r"__|`+").unwrap(),
        multi_space: Regex::new(r"\s{2,}").unwrap(),
        example_markers: Regex::new(
            r"(?i)\s*\b(Por ejemplo,|Otro caso:|Otro ejemplo:|Segundo caso:)\s*",
        )
        .unwrap(),
        json_fence: Regex::new(r"(?is)```(?:json)?\s*([\s\S]*?)```").unwrap(),
    })
}

pub fn plain_keywords(text: &str) -> String {
    text.replace('*', "")
}

#[cfg(test)]
pub fn keyword_segments(text: &str) -> Vec<(String, bool)> {
    let re = Regex::new(r"\*\*([^*]+?)\*\*").unwrap();
    let mut parts: Vec<(String, bool)> = Vec::new();
    let mut pos = 0usize;
    for m in re.find_iter(text).take(MAX_KEYWORDS) {
        let before = plain_keywords(&text[pos..m.start()]);
        if !before.is_empty() {
            parts.push((before, false));
        }
        if let Some(cap) = re.captures(m.as_str()).and_then(|c| c.get(1)) {
            let inner = plain_keywords(cap.as_str());
            if !inner.is_empty() {
                parts.push((inner, true));
            }
        }
        pos = m.end();
    }
    let tail = plain_keywords(&text[pos..]);
    if !tail.is_empty() {
        parts.push((tail, false));
    }
    parts
}

fn operator_replacement(op: &str) -> &'static str {
    match op {
        r"\cdot" | r"\times" => " por ",
        r"\div" => " dividido ",
        r"\leq" | r"\le" => " menor o igual que ",
        r"\geq" | r"\ge" => " mayor o igual que ",
        r"\neq" => " distinto de ",
        r"\equiv" => " congruente con ",
        r"\pm" => " más o menos ",
        r"\mid" => " divide a ",
        r"\in" => " pertenece a ",
        r"\infty" => " infinito ",
        _ => "",
    }
}

fn is_typographic_latex(cmd: &str) -> bool {
    matches!(
        cmd,
        "left" | "right" | "displaystyle" | "textstyle" | "quad" | "qquad" | "limits"
    )
}

pub fn clean_spoken(value: &str, keep_keywords: bool) -> String {
    let re = regexes();
    let t = re.latex_wrapper.replace_all(value, "$1");
    let t = re.latex_fraction.replace_all(&t, "$1 sobre $2");
    let t = re.latex_sqrt.replace_all(&t, "raíz de $1");
    let t = re
        .latex_operators
        .replace_all(&t, |c: &Captures<'_>| operator_replacement(&c[0]));
    let t = re.math_delims.replace_all(&t, "");
    let t = re.latex_leftover.replace_all(&t, |c: &Captures<'_>| {
        let cmd = &c[1];
        if is_typographic_latex(cmd) {
            String::new()
        } else {
            cmd.to_string()
        }
    });
    let t = re.braces.replace_all(&t, "");
    let t = re.md_marks.replace_all(&t, "");
    let t = re.multi_space.replace_all(&t, " ");
    let trimmed = t.trim();
    if keep_keywords {
        trimmed.to_string()
    } else {
        plain_keywords(trimmed)
    }
}

pub fn format_examples(value: &str) -> String {
    if value.is_empty() {
        return String::new();
    }
    let replaced = regexes()
        .example_markers
        .replace_all(value, |c: &Captures<'_>| format!("\n• {} ", &c[1]));
    replaced.trim().to_string()
}

pub fn parse_assist_lines(text: &str, partial: bool) -> Option<CoachAssist> {
    let raw = text.trim();
    if raw.is_empty() {
        return None;
    }
    let re = &regexes().assist_line;
    let mut respuesta = String::new();
    let mut ampliada = String::new();
    let mut pregunta = String::new();
    let mut ideas: Vec<String> = Vec::new();

    for line in raw.lines() {
        let Some(cap) = re.captures(line) else {
            continue;
        };
        let tag = &cap[1];
        let value = clean_spoken(&cap[2], true);
        match tag {
            "R" => respuesta = value,
            "A" => ampliada = value,
            "P" => pregunta = plain_keywords(&value),
            "I" => {
                ideas = plain_keywords(&value)
                    .split(';')
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .take(3)
                    .map(ToString::to_string)
                    .collect();
            }
            _ => {}
        }
    }

    if respuesta.is_empty() && pregunta.is_empty() {
        return None;
    }
    let details_marked = if !respuesta.is_empty() && !ampliada.is_empty() {
        format_examples(&ampliada)
    } else {
        String::new()
    };
    let answer_plain = plain_keywords(&respuesta);
    let details_plain = plain_keywords(&details_marked);

    Some(CoachAssist {
        pregunta_es: pregunta,
        answer_plain,
        answer_marked: respuesta,
        details_plain,
        details_marked,
        ideas_clave: ideas,
        provider: String::new(),
        partial,
    })
}

pub fn parse_assist_json(text: &str, partial: bool) -> Option<CoachAssist> {
    let mut raw = text.trim().to_string();
    if raw.is_empty() {
        return None;
    }
    if let Some(cap) = regexes().json_fence.captures(&raw) {
        raw = cap[1].trim().to_string();
    }
    let start = raw.find('{')?;
    let end = raw.rfind('}')?;
    if end <= start {
        return None;
    }
    let data: Value = serde_json::from_str(&raw[start..=end]).ok()?;
    let pregunta = data
        .get("pregunta_es")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_string();

    let respuestas = extract_string_list(data.get("respuestas"), 2);
    let ideas = extract_string_list(data.get("ideas_clave"), 3);
    if pregunta.is_empty() && respuestas.is_empty() {
        return None;
    }
    let answer = respuestas.first().cloned().unwrap_or_default();
    let details = respuestas.get(1).cloned().unwrap_or_default();
    Some(CoachAssist {
        pregunta_es: pregunta,
        answer_plain: answer.clone(),
        answer_marked: answer,
        details_plain: details.clone(),
        details_marked: details,
        ideas_clave: ideas,
        provider: String::new(),
        partial,
    })
}

fn extract_string_list(value: Option<&Value>, limit: usize) -> Vec<String> {
    let Some(v) = value else {
        return Vec::new();
    };
    let items: Vec<String> = match v {
        Value::Array(arr) => arr.iter().map(value_to_string).collect(),
        Value::Null => Vec::new(),
        other => vec![value_to_string(other)],
    };
    items
        .into_iter()
        .map(|s| clean_spoken(&s, false))
        .filter(|s| !s.is_empty())
        .take(limit)
        .collect()
}

fn value_to_string(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => String::new(),
        other => other.to_string(),
    }
}

pub fn parse_assist(text: &str, partial: bool) -> Option<CoachAssist> {
    parse_assist_lines(text, partial).or_else(|| parse_assist_json(text, partial))
}

#[derive(Debug, Default)]
pub struct StreamingDiff {
    emitted_answer: String,
    emitted_details: String,
    emitted_ideas: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SectionUpdate {
    pub answer_delta: Option<String>,
    pub details_delta: Option<String>,
    pub ideas_updated: Option<Vec<String>>,
}

impl StreamingDiff {
    pub fn apply(&mut self, assist: &CoachAssist) -> SectionUpdate {
        let answer_delta = compute_delta(&mut self.emitted_answer, &assist.answer_marked);
        let details_delta = compute_delta(&mut self.emitted_details, &assist.details_marked);
        let ideas_updated = if !assist.ideas_clave.is_empty()
            && assist.ideas_clave != self.emitted_ideas
        {
            self.emitted_ideas = assist.ideas_clave.clone();
            Some(assist.ideas_clave.clone())
        } else {
            None
        };
        SectionUpdate {
            answer_delta,
            details_delta,
            ideas_updated,
        }
    }
}

fn compute_delta(emitted: &mut String, current: &str) -> Option<String> {
    if current.is_empty() || current == emitted.as_str() {
        return None;
    }
    if let Some(suffix) = current.strip_prefix(emitted.as_str()) {
        if suffix.is_empty() {
            return None;
        }
        let delta = suffix.to_string();
        emitted.push_str(&delta);
        return Some(delta);
    }
    // If cleaning/formatting rewrote a previously emitted prefix, only emit when
    // current grew longer than emitted so callers never receive duplicate chunks.
    if current.len() > emitted.len() && current.is_char_boundary(emitted.len()) {
        let delta = current[emitted.len()..].to_string();
        *emitted = current.to_string();
        if !delta.is_empty() {
            return Some(delta);
        }
    }
    None
}
