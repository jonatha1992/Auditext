//! Modos de asistencia, reglas de respuesta y armado de prompts del coach.

const COACH_TEMPLATE: &str = include_str!("prompts/coach_template.txt");
const PLAIN_LANGUAGE_RULES: &str = include_str!("prompts/plain_language_rules.txt");
const SPANISH_ORAL_STUDENT_STYLE: &str = include_str!("prompts/spanish_oral_student_style.txt");

const MODE_RESOLVER: &str = include_str!("prompts/mode_resolver.txt");
const MODE_EXAMEN_ORAL: &str = include_str!("prompts/mode_examen_oral.txt");
const MODE_PRUEBA_ORAL: &str = include_str!("prompts/mode_prueba_oral.txt");
const MODE_ENTREVISTA: &str = include_str!("prompts/mode_entrevista.txt");
const MODE_PRACTICA: &str = include_str!("prompts/mode_practica.txt");
const MODE_GENERAL: &str = include_str!("prompts/mode_general.txt");

const RULES_RESOLVER: &str = include_str!("prompts/rules_resolver.txt");
const RULES_EXAMEN_ORAL: &str = include_str!("prompts/rules_examen_oral.txt");
const RULES_PRUEBA_ORAL: &str = include_str!("prompts/rules_prueba_oral.txt");
const RULES_DEFAULT: &str = include_str!("prompts/rules_default.txt");

const INTENT_COMPARE: &str = include_str!("prompts/intent_compare.txt");
const INTENT_DEFINE: &str = include_str!("prompts/intent_define.txt");
const INTENT_EXPLAIN: &str = include_str!("prompts/intent_explain.txt");
const INTENT_ENUMERATE: &str = include_str!("prompts/intent_enumerate.txt");
const INTENT_JUSTIFY: &str = include_str!("prompts/intent_justify.txt");
const INTENT_EXEMPLIFY: &str = include_str!("prompts/intent_exemplify.txt");
const INTENT_SOLVE: &str = include_str!("prompts/intent_solve.txt");

pub const DEFAULT_SYSTEM_DEEPSEEK: &str = include_str!("prompts/system_deepseek.txt");
pub const DEFAULT_SYSTEM_GROQ: &str = include_str!("prompts/system_groq.txt");
pub const DEFAULT_SYSTEM_NVIDIA: &str = include_str!("prompts/system_nvidia.txt");

pub const MAX_CONTEXT_CHARS: usize = 1800;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AssistMode {
    Resolver,
    ExamenOral,
    PruebaOral,
    Entrevista,
    Practica,
    General,
}

impl AssistMode {
    pub fn from_str_lossy(value: &str) -> Self {
        match value.trim() {
            "resolver" => Self::Resolver,
            "examen_oral" => Self::ExamenOral,
            "prueba_oral" => Self::PruebaOral,
            "practica" => Self::Practica,
            "general" => Self::General,
            _ => Self::Entrevista,
        }
    }

    pub fn is_oral(self) -> bool {
        matches!(self, Self::Resolver | Self::ExamenOral | Self::PruebaOral)
    }

    pub fn is_long_form(self) -> bool {
        matches!(self, Self::Resolver | Self::ExamenOral)
    }

    pub fn role_instructions(self) -> &'static str {
        match self {
            Self::Resolver => MODE_RESOLVER,
            Self::ExamenOral => MODE_EXAMEN_ORAL,
            Self::PruebaOral => MODE_PRUEBA_ORAL,
            Self::Entrevista => MODE_ENTREVISTA,
            Self::Practica => MODE_PRACTICA,
            Self::General => MODE_GENERAL,
        }
    }

    pub fn response_rules(self) -> &'static str {
        match self {
            Self::Resolver => RULES_RESOLVER,
            Self::ExamenOral => RULES_EXAMEN_ORAL,
            Self::PruebaOral => RULES_PRUEBA_ORAL,
            Self::Entrevista | Self::Practica | Self::General => RULES_DEFAULT,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AnswerLang {
    Es,
    En,
    Auto,
}

impl AnswerLang {
    pub fn from_str_lossy(value: &str) -> Self {
        match value.trim() {
            "es" => Self::Es,
            "auto" => Self::Auto,
            _ => Self::En,
        }
    }

    pub fn prompt_label(self) -> &'static str {
        match self {
            Self::En => "SIEMPRE en inglés",
            Self::Es => "SIEMPRE en español",
            Self::Auto => "en el mismo idioma en que habla el INTERLOCUTOR",
        }
    }
}

pub fn resolve_answer_lang(mode: AssistMode, requested: AnswerLang) -> AnswerLang {
    if mode.is_oral() {
        AnswerLang::Es
    } else {
        requested
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum QuestionIntent {
    #[default]
    None,
    Compare,
    Define,
    Explain,
    Enumerate,
    Justify,
    Exemplify,
    Solve,
}

impl QuestionIntent {
    pub fn from_str_lossy(value: &str) -> Self {
        match value.trim() {
            "compare" => Self::Compare,
            "define" => Self::Define,
            "explain" => Self::Explain,
            "enumerate" => Self::Enumerate,
            "justify" => Self::Justify,
            "exemplify" => Self::Exemplify,
            "solve" => Self::Solve,
            _ => Self::None,
        }
    }

    pub fn rule(self) -> &'static str {
        match self {
            Self::None => "",
            Self::Compare => INTENT_COMPARE,
            Self::Define => INTENT_DEFINE,
            Self::Explain => INTENT_EXPLAIN,
            Self::Enumerate => INTENT_ENUMERATE,
            Self::Justify => INTENT_JUSTIFY,
            Self::Exemplify => INTENT_EXEMPLIFY,
            Self::Solve => INTENT_SOLVE,
        }
    }
}

#[derive(Debug, Clone, Copy)]
pub struct PromptInput<'a> {
    pub mode: AssistMode,
    pub answer_lang: AnswerLang,
    pub context: &'a str,
    pub utterance: &'a str,
    pub history: &'a str,
    pub intent: QuestionIntent,
}

pub fn truncate_context(context: &str) -> String {
    let ctx = context.trim();
    let char_count = ctx.chars().count();
    if char_count <= MAX_CONTEXT_CHARS {
        return ctx.to_string();
    }
    let cut: String = ctx.chars().take(MAX_CONTEXT_CHARS).collect();
    format!("{} […]", cut.trim_end())
}

pub fn build_coach_prompt(input: &PromptInput<'_>) -> String {
    let eff_lang = resolve_answer_lang(input.mode, input.answer_lang);
    let ctx_truncated = truncate_context(input.context);
    let context = if ctx_truncated.is_empty() {
        "(sin contexto)"
    } else {
        ctx_truncated.as_str()
    };
    let history_trimmed = input.history.trim();
    let history = if history_trimmed.is_empty() {
        "(sin historial previo)"
    } else {
        history_trimmed
    };
    let plain_language_rules = match eff_lang {
        AnswerLang::Es => SPANISH_ORAL_STUDENT_STYLE.to_string(),
        AnswerLang::Auto => format!(
            "{PLAIN_LANGUAGE_RULES}\nSolo para el texto en español: {SPANISH_ORAL_STUDENT_STYLE}"
        ),
        AnswerLang::En => PLAIN_LANGUAGE_RULES.to_string(),
    };

    COACH_TEMPLATE
        .replace("{role_instructions}", input.mode.role_instructions())
        .replace("{context}", context)
        .replace("{utterance}", input.utterance.trim())
        .replace("{history}", history)
        .replace("{answer_lang}", eff_lang.prompt_label())
        .replace("{plain_language_rules}", &plain_language_rules)
        .replace("{intent_rule}", input.intent.rule())
        .replace("{response_rules}", input.mode.response_rules())
}
