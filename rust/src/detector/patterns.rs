//! Expresiones regulares compiladas para detección y normalización oral.

use std::sync::LazyLock;

use fancy_regex::Regex as FancyRegex;
use regex::Regex;

const ORAL_COMMAND_STEMS: &[&str] = &[
    "expl[ií]c", "describ", "defin", "mencion", "justific", "compar", "analiz", "desarroll",
    "enumer", "nombr", "indic", "señal", "senal", "diferenci", "distingu", "relacion",
    "ejemplific", "caracteriz", "clasific", "argument", "fundament", "resolv", "calcul",
    "demostr", "plante", "detall", "ampli", "profundiz", "cont", r"cu[eé]nt", "habl",
    "decim", "dec", r"d[ií]g", "resuelv", "pens", "piens",
];

fn oral_command_stem_re() -> String {
    format!("(?:{})", ORAL_COMMAND_STEMS.join("|"))
}

fn oral_command_re() -> String {
    format!(
        "{}(?:[aáeéií]|ar|er|ir)(?:me|nos|lo|la|los|las|le|les)?",
        oral_command_stem_re()
    )
}

const CONFIRMATION_TAG: &str = r"(?:no|verdad|cierto|s[ií]|ok|viste|entend[eé]s|se\s+entiende|me\s+explico|correcto|vale)";

pub(super) static WHITESPACE_RUN: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\s+").expect("valid WHITESPACE_RUN"));

pub(super) static TERMINAL_CONTEXT_COMMAND: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(
        r#"(?i)(?:^|\bahora\b[,:]?\s+){}[aáeéií] ?(?:me|nos)(?:los?|las?)\b[^.!?¿"«»]*[.!?]?$"#,
        oral_command_stem_re()
    ))
    .expect("valid TERMINAL_CONTEXT_COMMAND")
});

pub(super) static QUESTION_START: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(
        r"(?i)\A\s*¿?\s*(?:qu[eé]|por\s+qu[eé]|para\s+qu[eé]|c[oó]mo|cu[aá]l(?:es)?|cu[aá]ndo|d[oó]nde|qui[eé]n(?:es)?|cu[aá]nt[oa]s?|{})\b",
        oral_command_re()
    ))
    .expect("valid QUESTION_START")
});

pub(super) static LEADING_CONFIRMATION_TAG: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(r"(?i)\A\s*¿\s*{CONFIRMATION_TAG}\s*\?\s*"))
        .expect("valid LEADING_CONFIRMATION_TAG")
});

pub(super) static TRAILING_CONFIRMATION_TAG: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(r"(?i)\s*,?\s*¿\s*{CONFIRMATION_TAG}\s*\?\s*$"))
        .expect("valid TRAILING_CONFIRMATION_TAG")
});

pub(super) static LEADING_DISCOURSE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\A\s*(?:bueno(?:\s+a\s+ver)?|bien|y\s+bueno|eh|este|a\s+ver|entonces|ahora|ah\b|vale\b|est[aá]\s+bien|mir[aá])\s*[,.:;!?-]*\s*",
    )
    .expect("valid LEADING_DISCOURSE")
});

pub(super) static ORAL_COMMAND_START: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(r"(?i)\A\s*(?:{})\b", oral_command_re()))
        .expect("valid ORAL_COMMAND_START")
});

pub(super) static INDIRECT_COMMAND_START: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\A\s*(?:necesito|quiero|quisiera|te\s+pido)(?:\s+que)?\s+(?:me\s+)?(?:explic|describ|defin|mencion|justific|compar|analiz|desarroll|enumer|nombr|indic|diferenci|relacion|ejemplific|resolv|calcul|demostr)\w*\b",
    )
    .expect("valid INDIRECT_COMMAND_START")
});

pub(super) static POLITE_REQUEST: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\A\s*(?:(?:a\s+ver\s+si\s+)?(?:me\s+)?(?:pod[eé]s|puede|podr[ií]as?)\s+(?:explic|dec|cont|describ|compar)\w*|(?:quiero|quisiera)\s+saber\b|necesito\s+(?:una\s+)?(?:comparaci[oó]n|explicaci[oó]n|definici[oó]n)\b)",
    )
    .expect("valid POLITE_REQUEST")
});

pub(super) static EMBEDDED_COMMAND: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(
        r"(?i)(?:^|:\s+|a\s+ver\s+si\s+)(?:{})\b",
        oral_command_re()
    ))
    .expect("valid EMBEDDED_COMMAND")
});

pub(super) static EMBEDDED_QUESTION: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\b(?:para\s+qu[eé]\s+sirv(?:e|en)|qu[eé]\s+(?:diferencia\s+hay|representa|muestra|modela|significa)|c[oó]mo\s+funciona|por\s+qu[eé]\s+importa|cu[aá]l(?:es)?\s+ser[ií]a(?:n)?)\b",
    )
    .expect("valid EMBEDDED_QUESTION")
});

pub(super) static EXPLANATORY_LEAD: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\A\s*(?:el\s+profesor|la\s+profesora|ya\s+sabemos|despu[eé]s\s+veremos|luego\s+veremos|estuvimos|estuve|hemos|se\s+explic[oó])\b",
    )
    .expect("valid EXPLANATORY_LEAD")
});

pub(super) static FEEDBACK_CONTEXT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\b(?:porque|explicaste|falt[oó]|estuvo|fue|qued[oó]|muy\s+buena?)\b")
        .expect("valid FEEDBACK_CONTEXT")
});

pub(super) static SHORT_CONTEXTUAL_QUESTION: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\A\s*¿\s*(?:(?:y\s+)?(?:qué|por\s+qué|para\s+qué|cómo|cuál(?:es)?|cuándo|dónde|quién(?:es)?|cuánt[oa]s?)\b|y\s+.+?)\s*\?\s*$",
    )
    .expect("valid SHORT_CONTEXTUAL_QUESTION")
});

pub(super) static INCOMPATIBLE_SCRIPT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"[\u{3040}-\u{30ff}\u{3400}-\u{9fff}\u{ac00}-\u{d7af}]")
        .expect("valid INCOMPATIBLE_SCRIPT")
});

pub(super) static COORDINATED_OBJECT_QUESTION: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\A(¿[^¿?!.]{8,})\? y ((?:qu[eé] (?:intervalos?|subintervalos?|mitad(?:es)?|ramas?)|cu[aá]l(?:es)?) (?:conserva|retiene|descarta)\?)$",
    )
    .expect("valid COORDINATED_OBJECT_QUESTION")
});

pub(super) static CLOSED_QUESTION: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"¿[^?]{2,}\?").expect("valid CLOSED_QUESTION"));

pub(super) static CLOSED_QUESTION_8: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\A¿[^?]{8,}\?").expect("valid CLOSED_QUESTION_8"));

pub(super) static EXAMPLE_FOLLOW_UP: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(r"(?i)(?<=\?) dame un ejemplo[.!]?$").expect("valid EXAMPLE_FOLLOW_UP")
});

pub(super) static SENTENCE_SPLIT: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(r"(?<=[.!?。！？])\s+|\n+").expect("valid SENTENCE_SPLIT")
});

pub(super) static CANONICAL_DIFF_FIX: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(
        r"(?i)\A(qué\s+diferencia(?:\s+(?!hay\b|existe\b|entre\b)[\wáéíóúñ-]+)?)\s+entre\b",
    )
    .expect("valid CANONICAL_DIFF_FIX")
});

pub(super) static CANONICAL_DIFF_PREFIX: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\Adiferencia\s+entre\b").expect("valid CANONICAL_DIFF_PREFIX")
});

pub(super) static REPAIR_DIA_RAMA: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\bd[ií]a\s+rama\b").expect("valid REPAIR_DIA_RAMA"));
pub(super) static REPAIR_DIA_GRAMA: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\bd[ií]a\s+grama\b").expect("valid REPAIR_DIA_GRAMA"));
pub(super) static REPAIR_USO_Y: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\bcasos?\s+de\s+usoy\b").expect("valid REPAIR_USO_Y"));
pub(super) static REPAIR_CAS_USO: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\bcas\s+del\s+uso\b").expect("valid REPAIR_CAS_USO"));
pub(super) static FORK_JOIN_CUE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\b(?:nodos?|join)\b").expect("valid FORK_JOIN_CUE"));
pub(super) static REPAIR_FORK: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(r"(?i)\bfor\b(?=\s+o\s+join\b)").expect("valid REPAIR_FORK")
});
pub(super) static ACADEMIC_CUE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\b(?:diagramas?|nodos?|asociaci[oó]n|multiplicidad|modelos?|clases?|grafos?)\b")
        .expect("valid ACADEMIC_CUE")
});
pub(super) static REPAIR_EH_QUE: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(r"(?i)\beh\s+(?=(?:representa|muestra|modela|sirve)\b)")
        .expect("valid REPAIR_EH_QUE")
});
pub(super) static MULTIPART_CASE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\A(en\s+un\s+caso\s+de\s+uso\s+de\s+[^.?!]+)\.\s*([^.?!]{3,100}?\s+incluir[ií]as)\.\s*(considerando\s+[^.?!]+)[.?!]?$\z",
    )
    .expect("valid MULTIPART_CASE")
});

pub(super) static INTENT_PATTERNS: LazyLock<Vec<(&'static str, Regex)>> = LazyLock::new(|| {
    vec![
        (
            "compare",
            Regex::new(r"\b(?:diferenci|distingu|compar|versus|ventajas?\s+[^?]+?\s+frente\s+a\b)")
                .expect("valid intent compare"),
        ),
        (
            "define",
            Regex::new(r"\b(?:defin|qu[eé]\s+(?:es|son)\b|significa)").expect("valid intent define"),
        ),
        (
            "explain",
            Regex::new(r"\b(?:explic|describ|funci[oó]n|c[oó]mo|para\s+qu[eé])")
                .expect("valid intent explain"),
        ),
        (
            "enumerate",
            Regex::new(r"\b(?:enumer|nombr|mencion|elementos|tipos|caracter[ií]sticas)")
                .expect("valid intent enumerate"),
        ),
        (
            "justify",
            Regex::new(r"\b(?:justific|por\s+qu[eé]|fundament)").expect("valid intent justify"),
        ),
        (
            "exemplify",
            Regex::new(r"\b(?:ejemplific|ejemplo)").expect("valid intent exemplify"),
        ),
        (
            "solve",
            Regex::new(r"\b(?:resolv|calcul|demostr|plante)").expect("valid intent solve"),
        ),
    ]
});
