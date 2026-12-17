//! Normalización de términos hablados (F1, métricas y preguntas tras preámbulo).

use std::sync::LazyLock;

use fancy_regex::Regex as FancyRegex;
use regex::Regex;

const CLASSIFICATION: &str = r"clasificaci[oó]n(?: binaria)?";
const DEFINITION: &str = r"qu[eé] es ";
const QUESTION_END: &str = r"[?.]?";
const ORAL_LEAD: &str = r"(?:ah|a ver|bueno|bien|dale|dame|dane|decime|entonces|ahora|mir[aá]|arrancamos|arranquemos|empezamos|empecemos|vamos(?: con (?:la primera(?: pregunta)?|el tema))?)";
const ORAL_FORMAT: &str = r"(?:en una(?: sola)? frase|sin tecnicismos|con palabras simples|brevemente)";
const EXAM_COMMAND: &str = r"(?:defin[ií]a(?= gente inteligente\b)|defin(?:[ií](?:me)?|a)|explicá|expl[ií]came|contame|nombrá|mencioná|describ[ií]|compará|dame un ejemplo de)";
const EXAMPLE_REQUEST: &str = r"(?:con un ejemplo|un ejemplo|dame (?:un|\w+) ejemplos?)";

static PREFIXED_F1: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(
        r"(?i)\A(?P<lead>¿?en {CLASSIFICATION},? ¿?{DEFINITION}el )(?:efe uno (?:escolar|escor|score)|F1 score)(?P<tail> y [^¿?!.]+)?{QUESTION_END}\z"
    ))
    .expect("valid PREFIXED_F1")
});

static SPOKEN_F1: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(
        r"(?i)\A(?P<lead>¿?{DEFINITION})(?:la puntuaci[oó]n efe uno|el efe uno (?:escor|escolar|score))(?P<tail> en {CLASSIFICATION}(?: y [^¿?!.]+)?{QUESTION_END})\z"
    ))
    .expect("valid SPOKEN_F1")
});

static CORRUPTED_F1: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(
        r"(?i)\A(?P<lead>¿?{DEFINITION}el )ese uno escort(?P<tail>(?: en {CLASSIFICATION})?{QUESTION_END})\z"
    ))
    .expect("valid CORRUPTED_F1")
});

static F1_PAIR: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(r"(?i)(\bprecisi[oó]n y )recae(?=\s*(?:,? en una sola frase)?$)")
        .expect("valid F1_PAIR")
});

static MATERIAL_F1: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\bF1 score\b").expect("valid MATERIAL_F1"));

static MATERIAL_CLASSIFICATION: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(r"(?i)\b{CLASSIFICATION}\b")).expect("valid MATERIAL_CLASSIFICATION")
});

static NEURAL_CUE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\b(?:red(?:es)?\s+neuronal(?:es)?|entrenar|entrenamiento|gradiente|capas?|pesos?|modelo)\b",
    )
    .expect("valid NEURAL_CUE")
});

static OVERFIT_CUE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\b(?:modelo|datos|entrenamiento|generaliz\w*|clasificaci[oó]n|red(?:es)?\s+neuronal(?:es)?|validaci[oó]n)\b",
    )
    .expect("valid OVERFIT_CUE")
});

static RETRO_SPLIT: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\bretro\s+propagaci([oó])n\b").expect("valid RETRO_SPLIT"));

static OVERFIT_SPLIT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\b(el|del|un)\s+sobre\s+ajuste\b").expect("valid OVERFIT_SPLIT")
});

static CLIPPED_HYPERPARAMETER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(
        r"(?i)\Ae es un hiper par[aá]metro[.,]? dame dos ejemplos{QUESTION_END}\z"
    ))
    .expect("valid CLIPPED_HYPERPARAMETER")
});

static EMBEDDED_ORAL_PROMPT: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(&format!(
        r"(?i)\A(?P<lead>(?:{ORAL_LEAD}[,;: ]+)*)(?P<format>(?:{ORAL_FORMAT}[,;: ]+)*)¿? *(?P<prompt>(?:qu[eé] (?:es|son)|c[oó]mo funciona(?:n)?|para qu[eé] sirve(?:n)?|{EXAM_COMMAND}) +\w)"
    ))
    .expect("valid EMBEDDED_ORAL_PROMPT")
});

static TRANSITION: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(
        r"(?i)\b(?:ahora|chequeo r[aá]pido|otra pregunta|(?:primera|siguiente) pregunta|primera de arranque|(?:eso est[aá] (?:bien|correct[oa])|as[ií] est[aá] bien))[,;: ]+|(?:^|(?<=[,;:.!] ))(?:correcto|exacto|perfecto)[,;: ]+|(?<=[.;:!]) +|(?=\by si\b)",
    )
    .expect("valid TRANSITION")
});

static DIRECT_ASK: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(&format!(
        r"(?i)\A(?:{ORAL_FORMAT}[,;: ]+)*(?:qu[eé]|(?:por|para) qu[eé]|c[oó]mo(?! (?:un[ao]?|el|la|si|regla|siempre|por)\b)|(?:de )?cu[aá]l(?:es)?|cu[aá]ndo|d[oó]nde|qui[eé]n(?:es)?|cu[aá]nt[oa]s?|{EXAM_COMMAND}) +\w"
    ))
    .expect("valid DIRECT_ASK")
});

static CONDITIONAL_ASK: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\A(?:y )?si (?:[^?]+\?|.+?\b(?:qu[eé] (?:pasa|ocurre|cambia|sucede|har[ií]as)|cu[aá]l(?:es)? de|[,;] (?:cu[aá]l(?:es)?|c[oó]mo)) +\w)",
    )
    .expect("valid CONDITIONAL_ASK")
});

static TERMINAL_CLAUSE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"\A[^.!?¿»”"]+[.!?]?\z"#).expect("valid TERMINAL_CLAUSE")
});

static AGENT_SPLIT: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(r"(?i)\A¿?defin[ií]a gente(?= inteligente\b)").expect("valid AGENT_SPLIT")
});

static SPLIT_HYPERPARAMETERS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\A¿?qu[eé] son (?:los )?hiper (?:para metos?|par[aá]metros?)(?:[,.?]? (?:y )?(?:dame )?(?P<example>un ejemplo))?[.?]?\z",
    )
    .expect("valid SPLIT_HYPERPARAMETERS")
});

static ORAL_SIGNAL: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(&format!(
        r"(?i)\A\b(?:(?P<format>{ORAL_FORMAT}|{EXAMPLE_REQUEST})|qu[eé] (?:es|son)|cu[aá]l(?:es)?|d[oó]nde|por qu[eé]|para qué|para que(?! (?:un[ao]?|el|la|quede)\b)|cómo|como(?! (?:un[ao]?|el|la|si|siempre|por|para|no)\b| \w+ que\b)|cuándo|cuando(?! (?:quier[ae]s|un[ao]? de)\b)|(?:la )?diferencia entre|la pregunta es|def[ií]n(?:[ií][ií]?(?:me)?|[ií]?a)|explicá|expl[ií]came|contame|describ[ií]|compará|nombrá|mencioná|dame|decime)\b"
    ))
    .expect("valid ORAL_SIGNAL")
});

static EXAM_PREAMBLE: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(&format!(
        r"(?i)\A(?:(?:(?!(?:dame|decime)\b){ORAL_LEAD}|claro|listo|otra(?: r[aá]pida)?|parcial|primera(?: de esas? secci[oó]n)?|(?:sigamos|estamos) con el parcial|{ORAL_FORMAT}(?: tuya)?)[,;: ]+)+"
    ))
    .expect("valid EXAM_PREAMBLE")
});

static EXAM_BOUNDARY: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)[.;:!?]+ +|\b(?:otra r[aá]pida|ahora|primera de arranque|en una frase tuya|ya cubrimos eso|(?:siguiente|otra) pregunta)\b[,;: ]+",
    )
    .expect("valid EXAM_BOUNDARY")
});

static TEMPORAL_NOW: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\bahora que\b[^?;.!]*\b(?:pasamos|seguimos|terminamos|cambiamos|volvemos|empezamos)\b",
    )
    .expect("valid TEMPORAL_NOW")
});

static NOMINAL_PROMPT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\b(?:ahora(?:[,;: ]+(?:seguimos con|pasamos a|vamos con))?|seguimos con|pasamos a|vamos con)",
        r"[,;: ]+¿? *(?:(?P<difference>la diferencia entre \w[^.!?¿;:]*? y \w[^.!?¿;:]*)",
        r"|(?P<concept>el concepto de \w[^.!?¿;:]*)|qu[eé] pasa con (?P<topic>\w[^.!?¿;:]*)",
        r"|comparemos (?P<comparison>\w[^.!?¿;:]*? y \w[^.!?¿;:]*))[.!?]?\z",
    ))
    .expect("valid NOMINAL_PROMPT")
});

static TOPIC_EXAMPLE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\A(?:(?:el|la|los|las|un|una) )?\w+(?: (?:de )?\w+){0,2}(?:,? )(?:dame (?:un|\w+) ejemplos?|con un ejemplo)[.!]?\z",
    )
    .expect("valid TOPIC_EXAMPLE")
});

static EXAM_CONTEXT: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\A(?:en|con|para|dado|dada|si)\b").expect("valid EXAM_CONTEXT"));

static ORAL_WORD: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"[^\W_]+").expect("valid ORAL_WORD"));

pub fn has_exam_context(text: &str) -> bool {
    EXAM_CONTEXT.is_match(text)
}

pub fn is_temporal_transition(text: &str) -> bool {
    TEMPORAL_NOW.is_match(text)
}

pub fn permissive_exam_prompt(text: &str) -> String {
    if ORAL_WORD.find_iter(text).count() < 4 {
        return String::new();
    }
    let mut starts = vec![0usize];
    for m in EXAM_BOUNDARY.find_iter(text) {
        if !is_temporal_transition(&text[m.start()..]) {
            starts.push(m.end());
        }
    }
    for start in starts.into_iter().rev() {
        let clause = text[start..].trim_start();
        if is_temporal_transition(clause) {
            continue;
        }
        let head_cow = EXAM_PREAMBLE.replace(clause, "");
        let head = head_cow.trim_start_matches(['¿', ' ']);
        if let Ok(Some(caps)) = ORAL_SIGNAL.captures(head) {
            let sig_end = caps.get(0).map_or(0, |m| m.end());
            if ORAL_WORD.find_at(head, sig_end).is_some() {
                if caps.name("format").is_some() && !head.starts_with("un ejemplo de ") {
                    continue;
                }
                return head.to_string();
            }
        }
        if TOPIC_EXAMPLE.is_match(head) {
            return clause.to_string();
        }
    }
    String::new()
}

fn char_tail_byte_start(text: &str, max_chars: usize) -> usize {
    let total = text.chars().count();
    if total <= max_chars {
        return 0;
    }
    text.char_indices()
        .nth(total - max_chars)
        .map_or(0, |(idx, _)| idx)
}

fn terminal_exam_prompt(text: &str) -> String {
    let mut terminal = String::new();
    let min_start = char_tail_byte_start(text, 600);
    for transition in TRANSITION.find_iter(text).flatten() {
        let boundary = transition.start();
        if boundary < min_start {
            continue;
        }
        if is_temporal_transition(&text[boundary..]) {
            continue;
        }
        let suffix = &text[transition.end()..];
        let prefix = &text[..boundary];
        let last_open = prefix.rfind('¿').map(|i| i as isize).unwrap_or(-1);
        let last_close = prefix.rfind('?').map(|i| i as isize).unwrap_or(-1);
        if last_open > last_close || ends_with_own_question(prefix) {
            continue;
        }
        let check_src = if terminal.is_empty() {
            text
        } else {
            terminal.as_str()
        };
        if boundary > 0
            && boundary == transition.end()
            && DIRECT_ASK.is_match(check_src).unwrap_or(false)
        {
            continue;
        }
        if TERMINAL_CLAUSE.is_match(suffix)
            && (DIRECT_ASK.is_match(suffix).unwrap_or(false) || CONDITIONAL_ASK.is_match(suffix))
        {
            terminal = suffix.to_string();
        }
    }
    terminal
}

/// Si lo anterior ya es una pregunta, no es preámbulo: se contestan las dos.
fn ends_with_own_question(prefix: &str) -> bool {
    let body = prefix.trim_end().trim_end_matches(['.', '!', '?', ',', ' ']);
    let last = body.rsplit(['.', '!', '?']).next().unwrap_or("");
    last.split_whitespace().count() >= 4 && super::patterns::QUESTION_START.is_match(last)
}

pub fn recover_f1_question(text: &str, material: &str) -> String {
    if let Some(caps) = PREFIXED_F1.captures(text) {
        let raw_lead = caps.name("lead").map_or("", |m| m.as_str());
        let lead = raw_lead.strip_prefix('¿').unwrap_or(raw_lead).replace('¿', "");
        let raw_tail = caps.name("tail").map_or("", |m| m.as_str());
        let tail = F1_PAIR.replace_all(raw_tail, "${1}recall");
        return format!("¿{lead}F1 score{tail}?");
    }
    if let Some(caps) = SPOKEN_F1.captures(text) {
        let lead = caps.name("lead").map_or("", |m| m.as_str());
        let raw_tail = caps.name("tail").map_or("", |m| m.as_str());
        let tail = F1_PAIR.replace_all(raw_tail, "${1}recall");
        return format!("{lead}el F1 score{tail}");
    }
    if let Some(caps) = CORRUPTED_F1.captures(text)
        && MATERIAL_F1.is_match(material)
        && MATERIAL_CLASSIFICATION.is_match(material)
    {
        let lead = caps.name("lead").map_or("", |m| m.as_str());
        let tail = caps.name("tail").map_or("", |m| m.as_str());
        return format!("{lead}F1 score{tail}");
    }
    String::new()
}

pub fn normalize_spoken_ml_question(text: &str, material: &str) -> (String, Vec<String>) {
    if CLIPPED_HYPERPARAMETER.is_match(text) {
        return (
            "qué es un hiperparámetro dame dos ejemplos".to_string(),
            vec!["hiperparametro".to_string()],
        );
    }
    let mut reasons = Vec::new();
    let recovered = recover_f1_question(text, material);
    if !recovered.is_empty() {
        return (recovered, vec!["f1_score".to_string()]);
    }
    if let Some(caps) = NOMINAL_PROMPT.captures_at(text, char_tail_byte_start(text, 600))
        && !is_temporal_transition(text)
    {
        for (group, lead) in [
            ("difference", "Cuál es"),
            ("concept", "Cuál es"),
            ("topic", "Qué pasa con"),
            ("comparison", "Cómo se comparan"),
        ] {
            if let Some(topic) = caps.name(group) {
                return (
                    format!("¿{lead} {}?", topic.as_str().trim()),
                    vec!["pregunta_tras_transicion".to_string()],
                );
            }
        }
    }
    let terminal = terminal_exam_prompt(text);
    let mut normalized = if !terminal.is_empty() {
        reasons.push("pregunta_tras_transicion".to_string());
        format!("¿{terminal}")
    } else if !is_temporal_transition(text) {
        if let Ok(Some(caps)) = EMBEDDED_ORAL_PROMPT.captures(text) {
            let lead = caps.name("lead").map_or("", |m| m.as_str());
            let fmt = caps.name("format").map_or("", |m| m.as_str());
            if !lead.is_empty() || !fmt.is_empty() {
                let prompt_start = caps.name("prompt").map_or(0, |m| m.start());
                let request = &text[prompt_start..];
                let format_hint = fmt.trim_end_matches([' ', ',', ';', ':']);
                reasons.push("pregunta_tras_preambulo".to_string());
                if format_hint.is_empty() {
                    format!("¿{request}")
                } else {
                    format!("¿{format_hint}, {request}")
                }
            } else {
                text.to_string()
            }
        } else {
            text.to_string()
        }
    } else {
        text.to_string()
    };

    if let Some(caps) = SPLIT_HYPERPARAMETERS.captures(&normalized) {
        let example = if caps.name("example").is_some() {
            " Dame un ejemplo"
        } else {
            ""
        };
        reasons.push("hiperparametros".to_string());
        return (format!("¿Qué son los hiperparámetros?{example}"), reasons);
    }

    if let Ok(Some(m)) = AGENT_SPLIT.find(&normalized) {
        normalized = format!("¿definí agente{}", &normalized[m.end()..]);
        reasons.push("agente_inteligente".to_string());
    }

    if NEURAL_CUE.is_match(&normalized) {
        let repaired = RETRO_SPLIT.replace_all(&normalized, "retropropagaci${1}n");
        if repaired.as_ref() != normalized {
            normalized = repaired.into_owned();
            reasons.push("retropropagacion".to_string());
        }
    }

    if OVERFIT_CUE.is_match(&normalized) {
        let repaired = OVERFIT_SPLIT.replace_all(&normalized, "${1} sobreajuste");
        if repaired.as_ref() != normalized {
            normalized = repaired.into_owned();
            reasons.push("sobreajuste".to_string());
        }
    }

    (normalized, reasons)
}
