//! Detección de finales colgantes y expansión de consignas elípticas.

use std::sync::LazyLock;

use fancy_regex::Regex as FancyRegex;
use regex::Regex;

static NARRATIVE_VERB: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\b(?:permite|representa|muestra|modela|qued[oó]|quedaron|fue|fueron|vimos|analizamos|explicamos|estuvimos|usamos|comentamos|hablamos|sirve|son|es)\b",
    )
    .expect("valid NARRATIVE_VERB regex")
});

static DANGLING_QUESTION_END: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\b(?:y|o|de|del|la|el|los|las|que|qué|entre|para|por|con|sin|un|una|frente(?:\s+a)?)\s*$",
    )
    .expect("valid DANGLING_QUESTION_END regex")
});

static POLITE_LEAD: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\A(?:me\s+gustar[ií]a|quisiera|quiero)\s+(?:conocer|saber|entender)\s+")
        .expect("valid POLITE_LEAD regex")
});

static LOWER_VENTAJAS: LazyLock<FancyRegex> = LazyLock::new(|| {
    FancyRegex::new(r"(?<=las\s)(?:Ventajas|Desventajas)")
        .expect("valid LOWER_VENTAJAS regex")
});

struct ExpansionRule {
    regex: Regex,
    format: fn(&regex::Captures<'_>) -> String,
}

static EXPANSIONS: LazyLock<Vec<ExpansionRule>> = LazyLock::new(|| {
    vec![
        ExpansionRule {
            regex: Regex::new(r"(?i)\A(?:las\s+)?caracter[ií]sticas(\s+principales)?\s+(del?\s+.+)\z")
                .expect("valid expansion 0"),
            format: |c| {
                let g1 = c.get(1).map_or("", |m| m.as_str());
                let g2 = c.get(2).map_or("", |m| m.as_str());
                format!("¿Cuáles son las características{g1} {g2}?")
            },
        },
        ExpansionRule {
            regex: Regex::new(
                r"(?i)\A([^,;:.?!]+?)[,;:]?\s+((?:en\s+)?una\s+(?:sola\s+)?(?:frase|oraci[oó]n)(?:\s+(?:(?:bien|muy)\s+)?(?:simple|sencilla|breve))?)\z",
            )
            .expect("valid expansion 1"),
            format: |c| {
                let g1 = c.get(1).map_or("", |m| m.as_str());
                let g2 = c.get(2).map_or("", |m| m.as_str());
                format!("¿Qué es {g1}, {g2}?")
            },
        },
        ExpansionRule {
            regex: Regex::new(r"(?i)\A(?:la\s+)?comparaci[oó]n(?:\s+entre)?\s+(.+?)\s+y\s+(.+)\z")
                .expect("valid expansion 2"),
            format: |c| {
                let g1 = c.get(1).map_or("", |m| m.as_str());
                let g2 = c.get(2).map_or("", |m| m.as_str());
                format!("¿Cómo se comparan {g1} y {g2}?")
            },
        },
        ExpansionRule {
            regex: Regex::new(r"(?i)\A(.+?)\s+versus\s+(.+)\z").expect("valid expansion 3"),
            format: |c| {
                let g1 = c.get(1).map_or("", |m| m.as_str());
                let g2 = c.get(2).map_or("", |m| m.as_str());
                format!("¿Cuál es la diferencia entre {g1} y {g2}?")
            },
        },
        ExpansionRule {
            regex: Regex::new(r"(?i)\A(?:la\s+)?funci[oó]n\s+(de(?:l|\s+la)?\s+.+)\z")
                .expect("valid expansion 4"),
            format: |c| {
                let g1 = c.get(1).map_or("", |m| m.as_str());
                format!("¿Cuál es la función {g1}?")
            },
        },
        ExpansionRule {
            regex: Regex::new(r"(?i)\A(?:los\s+)?elementos\s+(de(?:l|\s+la)?\s+.+)\z")
                .expect("valid expansion 5"),
            format: |c| {
                let g1 = c.get(1).map_or("", |m| m.as_str());
                format!("¿Cuáles son los elementos {g1}?")
            },
        },
        ExpansionRule {
            regex: Regex::new(r"(?i)\A(?:las\s+)?(ventajas|desventajas)\s+(de(?:l|\s+la)?\s+.+)\z")
                .expect("valid expansion 6"),
            format: |c| {
                let g1 = c.get(1).map_or("", |m| m.as_str());
                let g2 = c.get(2).map_or("", |m| m.as_str());
                format!("¿Cuáles son las {g1} {g2}?")
            },
        },
        ExpansionRule {
            regex: Regex::new(r"(?i)\A(?:un\s+)?ejemplo\s+(de(?:l|\s+la)?\s+.+)\z")
                .expect("valid expansion 7"),
            format: |c| {
                let g1 = c.get(1).map_or("", |m| m.as_str());
                format!("¿Podés dar un ejemplo {g1}?")
            },
        },
        ExpansionRule {
            regex: Regex::new(r"(?i)\A(?:la\s+)?relaci[oó]n\s+(entre\s+.+)\z")
                .expect("valid expansion 8"),
            format: |c| {
                let g1 = c.get(1).map_or("", |m| m.as_str());
                format!("¿Qué relación hay {g1}?")
            },
        },
    ]
});

const LOWER_AFTER: &[&str] = &["¿Cómo se comparan ", "¿Cuál es la diferencia entre "];

pub fn is_dangling_question_end(text: &str) -> bool {
    DANGLING_QUESTION_END.is_match(text)
}

pub fn expand_elliptical_prompt(elliptical: &str) -> Option<String> {
    if elliptical.chars().count() > 120
        || is_dangling_question_end(elliptical)
        || NARRATIVE_VERB.is_match(elliptical)
    {
        return None;
    }
    let prompt = POLITE_LEAD.replace(elliptical, "");
    for rule in EXPANSIONS.iter() {
        let Some(captures) = rule.regex.captures(&prompt) else {
            continue;
        };
        let mut question = (rule.format)(&captures);
        for prefix in LOWER_AFTER {
            if let Some(rest) = question.strip_prefix(prefix) {
                let mut chars = rest.chars();
                if let Some(first) = chars.next() {
                    let lowered: String = first.to_lowercase().collect();
                    question = format!("{prefix}{lowered}{}", chars.as_str());
                }
                break;
            }
        }
        let final_q = LOWER_VENTAJAS
            .replace_all(&question, |caps: &fancy_regex::Captures<'_>| {
                caps.get(0)
                    .map(|m| m.as_str().to_lowercase())
                    .unwrap_or_default()
            })
            .into_owned();
        return Some(final_q);
    }
    None
}
