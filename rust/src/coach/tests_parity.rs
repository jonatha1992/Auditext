//! Pruebas de paridad de configuración, claves e historial del coach.

use serde::Deserialize;

use super::config::OpenAiProviderConfig;
use super::history::HistoryBuffer;
use super::keys::{KeyPool, collect_api_keys_with, sanitize_api_key};
use super::parser::{keyword_segments, parse_assist};
use super::prompt::{AnswerLang, AssistMode, PromptInput, QuestionIntent, build_coach_prompt};
use super::sse::{SseItem, SseParser};

const PROMPT_PARITY_JSON: &str =
    include_str!("../../tests/fixtures/coach/prompt_parity_cases.json");
const PARSER_PARITY_JSON: &str =
    include_str!("../../tests/fixtures/coach/parser_parity_cases.json");

#[derive(Deserialize)]
struct PromptParityCase {
    name: String,
    mode: String,
    answer_lang: String,
    context: String,
    utterance: String,
    history: String,
    intent: String,
    expected_prompt: String,
}

#[derive(Deserialize)]
struct ParserParityCase {
    name: String,
    raw: String,
    pregunta_es: String,
    answer_plain: String,
    details_plain: String,
    answer_marked: String,
    details_marked: String,
    ideas_clave: Vec<String>,
}

#[test]
fn prompt_parity_byte_for_byte_against_python() {
    let cases: Vec<PromptParityCase> =
        serde_json::from_str(PROMPT_PARITY_JSON).expect("valid prompt parity fixture");
    assert_eq!(cases.len(), 4);
    for case in cases {
        let actual = build_coach_prompt(&PromptInput {
            mode: AssistMode::from_str_lossy(&case.mode),
            answer_lang: AnswerLang::from_str_lossy(&case.answer_lang),
            context: &case.context,
            utterance: &case.utterance,
            history: &case.history,
            intent: QuestionIntent::from_str_lossy(&case.intent),
        });
        assert_eq!(
            actual, case.expected_prompt,
            "prompt mismatch in case '{}'",
            case.name
        );
    }
}

#[test]
fn parser_parity_against_python_outputs() {
    let cases: Vec<ParserParityCase> =
        serde_json::from_str(PARSER_PARITY_JSON).expect("valid parser parity fixture");
    assert!(cases.len() >= 5);
    for case in cases {
        let parsed = parse_assist(&case.raw, false)
            .unwrap_or_else(|| panic!("failed to parse case '{}'", case.name));
        assert_eq!(parsed.pregunta_es, case.pregunta_es, "pregunta: {}", case.name);
        assert_eq!(parsed.answer_plain, case.answer_plain, "answer_plain: {}", case.name);
        assert_eq!(parsed.details_plain, case.details_plain, "details_plain: {}", case.name);
        assert_eq!(parsed.answer_marked, case.answer_marked, "answer_marked: {}", case.name);
        assert_eq!(parsed.details_marked, case.details_marked, "details_marked: {}", case.name);
        assert_eq!(parsed.ideas_clave, case.ideas_clave, "ideas: {}", case.name);
    }
}

#[test]
fn keyword_segments_caps_at_three_and_strips_dangling_asterisks() {
    let segs = keyword_segments("Uno **a** dos **b** tres **c** cuatro **d** y *suelto");
    let highlighted: Vec<&str> = segs
        .iter()
        .filter(|(_, is_kw)| *is_kw)
        .map(|(s, _)| s.as_str())
        .collect();
    assert_eq!(highlighted, vec!["a", "b", "c"]);
    let full: String = segs.iter().map(|(s, _)| s.as_str()).collect();
    assert!(!full.contains('*'));
    assert_eq!(full, "Uno a dos b tres c cuatro d y suelto");
}

#[test]
fn sse_parser_handles_split_chunks_and_done() {
    let mut parser = SseParser::new();
    let part1 = b": keep-alive\ndata: {\"choices\":[{\"delta\":{\"content\":\"R: Hola ";
    let part2 = b"mundo\"}}]}\n\ndata: {\"choices\":[{\"delta\":{\"content\":\"!\\nI: a; b\"}}]}\ndata: [DONE]\n";
    let items1 = parser.push_bytes(part1).unwrap();
    assert!(items1.is_empty());
    let items2 = parser.push_bytes(part2).unwrap();
    assert_eq!(
        items2,
        vec![
            SseItem::Delta("R: Hola mundo".to_string()),
            SseItem::Delta("!\nI: a; b".to_string()),
            SseItem::Done,
        ]
    );
    assert!(parser.is_done());
    assert!(parser.push_bytes(b"data: ignored\n").unwrap().is_empty());
}

#[test]
fn history_buffer_is_bounded_and_preserves_recent() {
    let mut buf = HistoryBuffer::new(4);
    for i in 1..=3 {
        buf.push_interlocutor(&format!("Pregunta {i}"));
        buf.push_assistant(&format!("Respuesta {i}"));
    }
    assert_eq!(buf.len(), 4);
    let recent = buf.format_recent(4);
    assert_eq!(
        recent,
        "INTERLOCUTOR: Pregunta 2\nASISTENTE: Respuesta 2\nINTERLOCUTOR: Pregunta 3\nASISTENTE: Respuesta 3"
    );
}

#[test]
fn key_pool_sanitizes_dedupes_and_masks_labels() {
    assert_eq!(sanitize_api_key("  'sk-real-123'  ").as_deref(), Some("sk-real-123"));
    assert_eq!(sanitize_api_key("your-api-key-here"), None);
    assert_eq!(sanitize_api_key("tu_clave"), None);
    let keys = collect_api_keys_with("DEEPSEEK_API_KEY", |name| match name {
        "DEEPSEEK_API_KEYS" => Some("sk-1, your_key ; sk-2".to_string()),
        "DEEPSEEK_API_KEY" => Some("sk-2".to_string()),
        "DEEPSEEK_API_KEY_1" => Some("sk-3".to_string()),
        _ => None,
    });
    assert_eq!(keys, vec!["sk-1", "sk-2", "sk-3"]);
    let pool = KeyPool::new("DeepSeek", keys);
    let label = pool.label("sk-2");
    assert_eq!(label, "DeepSeek 2/3");
    assert!(!label.contains("sk-2"));
}

#[test]
fn openai_provider_configs_match_python_payload_rules() {
    let ds = OpenAiProviderConfig::deepseek(None);
    assert_eq!(ds.base_url, "https://api.deepseek.com");
    assert_eq!(ds.model, "deepseek-flash");
    let ds_body = ds.build_body("hola", None, 700);
    assert_eq!(ds_body["thinking"]["type"], "disabled");
    assert_eq!(ds_body["stream"], true);

    let groq = OpenAiProviderConfig::groq(None);
    assert_eq!(groq.model, "openai/gpt-oss-120b");
    assert_eq!(groq.effective_max_tokens(270), 700);
    let groq_body = groq.build_body("hola", None, 270);
    assert_eq!(groq_body["max_tokens"], 700);
    assert_eq!(groq_body["reasoning_effort"], "low");

    let nv = OpenAiProviderConfig::nvidia(None);
    assert_eq!(nv.model, "nvidia/nemotron-3.5-lightning-30b-a3b");
    let nv_body = nv.build_body("hola", None, 700);
    assert_eq!(nv_body["reasoning_budget"], 0);
}
