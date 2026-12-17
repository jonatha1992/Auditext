//! Parsing de turnos del simulador y recuperación de JSON truncado.

use serde_json::{Map, Value};

const VALID_ACTIONS: [&str; 3] = ["follow_up", "next_topic", "finish"];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SimulationTurn {
    pub action: String,
    pub question: String,
    pub feedback: String,
    pub strengths: Vec<String>,
    pub improvements: Vec<String>,
    pub example_answer: String,
}

fn text_list(value: Option<&Value>) -> Vec<String> {
    let Some(Value::Array(items)) = value else {
        return Vec::new();
    };
    items
        .iter()
        .filter_map(|item| {
            let s = match item {
                Value::String(s) => s.trim().to_owned(),
                Value::Null => String::new(),
                other => other.to_string().trim().to_owned(),
            };
            (!s.is_empty()).then_some(s)
        })
        .take(4)
        .collect()
}

fn str_field(map: &Map<String, Value>, key: &str) -> String {
    match map.get(key) {
        Some(Value::String(s)) => s.trim().to_owned(),
        Some(Value::Null) | None => String::new(),
        Some(other) => other.to_string().trim().to_owned(),
    }
}

fn strip_code_fence(raw: &str) -> &str {
    let text = raw.trim();
    if let Some(rest) = text.strip_prefix("```") {
        let rest = rest.strip_prefix("json").unwrap_or(rest);
        rest.strip_suffix("```").unwrap_or(rest).trim()
    } else {
        text
    }
}

pub fn close_truncated_json(text: &str) -> Option<Map<String, Value>> {
    let mut stack: Vec<char> = Vec::new();
    let mut in_string = false;
    let mut escaped = false;
    let mut cut: Option<(usize, Vec<char>)> = None;
    for (index, ch) in text.char_indices() {
        if in_string {
            if escaped {
                escaped = false;
            } else if ch == '\\' {
                escaped = true;
            } else if ch == '"' {
                in_string = false;
            }
            continue;
        }
        match ch {
            '"' => in_string = true,
            '{' => stack.push('}'),
            '[' => stack.push(']'),
            '}' | ']' => {
                stack.pop()?;
                cut = Some((index + ch.len_utf8(), stack.clone()));
            }
            ',' => cut = Some((index, stack.clone())),
            _ => {}
        }
    }
    let (end, still_open) = cut?;
    if still_open.is_empty() {
        return None;
    }
    let mut candidate = text[..end].trim_end().trim_end_matches(',').to_owned();
    for closer in still_open.into_iter().rev() {
        candidate.push(closer);
    }
    match serde_json::from_str::<Value>(&candidate).ok()? {
        Value::Object(map) => Some(map),
        _ => None,
    }
}

pub fn parse_simulation_turn(raw: &str) -> Result<SimulationTurn, String> {
    let text = strip_code_fence(raw);
    let payload = match serde_json::from_str::<Value>(text) {
        Ok(Value::Object(map)) => map,
        Ok(_) => return Err("The interview simulator response must be an object".into()),
        Err(_) => close_truncated_json(text)
            .ok_or_else(|| "The interview simulator returned invalid JSON".to_owned())?,
    };
    let action = str_field(&payload, "action");
    if !VALID_ACTIONS.contains(&action.as_str()) {
        let shown = if action.is_empty() { "(empty)" } else { &action };
        return Err(format!("Invalid simulator action: {shown}"));
    }
    let question = str_field(&payload, "question");
    if action != "finish" && question.is_empty() {
        return Err("A continuing turn requires a question".into());
    }
    Ok(SimulationTurn {
        action,
        question,
        feedback: str_field(&payload, "feedback"),
        strengths: text_list(payload.get("strengths")),
        improvements: text_list(payload.get("improvements")),
        example_answer: str_field(&payload, "example_answer"),
    })
}

pub fn parse_hint(raw: &str) -> Result<String, String> {
    let text = strip_code_fence(raw);
    let payload = serde_json::from_str::<Value>(text)
        .map_err(|_| "The simulator returned an invalid hint".to_owned())?;
    let hint = payload
        .as_object()
        .map(|m| str_field(m, "hint"))
        .unwrap_or_default();
    if hint.is_empty() {
        return Err("The simulator returned an empty hint".into());
    }
    Ok(hint)
}

#[cfg(test)]
mod tests {
    use serde_json::Value;

    use super::{close_truncated_json, parse_hint, parse_simulation_turn};

    const TRUNCATED_TURN: &str = concat!(
        "{\n",
        "  \"action\": \"follow_up\",\n",
        "  \"question\": \"¿Qué diferencia hay entre una clave primaria y una clave foránea?\",\n",
        "  \"feedback\": \"Explicaste bien la unicidad, pero no mencionaste la integridad referencial.\",\n",
        "  \"strengths\": [\"Definió la unicidad\", \"Usó un ejemplo concreto\"],\n",
        "  \"improvements\": [\"Faltó la integridad referencial\", \"No mencionó los índices\"],\n",
        "  \"example_answer\": \"La clave primaria identifica de forma única cada fila y no admite nulos; la clave forá"
    );

    #[test]
    fn parses_question_and_feedback_contract() {
        let raw = r#"{"action":"follow_up","question":"What did you learn?","feedback":"Clear example.","strengths":["specific"],"improvements":["quantify the result"],"example_answer":"I reduced processing time by 30 percent."}"#;
        let turn = parse_simulation_turn(raw).unwrap();
        assert_eq!(turn.action, "follow_up");
        assert_eq!(turn.question, "What did you learn?");
        assert_eq!(turn.feedback, "Clear example.");
        assert_eq!(turn.strengths, vec!["specific"]);
        assert_eq!(turn.improvements, vec!["quantify the result"]);
        assert_eq!(turn.example_answer, "I reduced processing time by 30 percent.");
    }

    #[test]
    fn rejects_invalid_action_and_missing_question() {
        let bad_action = r#"{"action":"continue_forever","question":"Next?","feedback":"","strengths":[],"improvements":[]}"#;
        assert!(parse_simulation_turn(bad_action).unwrap_err().contains("Invalid simulator action"));
        let missing_q = r#"{"action":"follow_up","question":"   ","feedback":"ok","strengths":[],"improvements":[]}"#;
        assert!(parse_simulation_turn(missing_q).unwrap_err().contains("requires a question"));
        let finish = parse_simulation_turn(r#"{"action":"finish","question":"","feedback":"Bien.","strengths":["claro"],"improvements":[]}"#).unwrap();
        assert_eq!(finish.action, "finish");
        assert!(finish.question.is_empty());
    }

    #[test]
    fn handles_fenced_json_and_caps_lists_at_four() {
        let raw = "```json\n{\"action\":\"next_topic\",\"question\":\"¿Cómo escalaste la API?\",\"feedback\":\"Claro\",\"strengths\":[\"1\",\"2\",\"3\",\"4\",\"5\"],\"improvements\":[\"Trade-offs\"],\"example_answer\":\"Caché.\"}\n```";
        let turn = parse_simulation_turn(raw).unwrap();
        assert_eq!(turn.question, "¿Cómo escalaste la API?");
        assert_eq!(turn.strengths, vec!["1", "2", "3", "4"]);
    }

    #[test]
    fn truncated_turn_recovers_complete_fields_and_drops_half_written_field() {
        assert!(serde_json::from_str::<Value>(TRUNCATED_TURN).is_err());
        let turn = parse_simulation_turn(TRUNCATED_TURN).unwrap();
        assert_eq!(turn.action, "follow_up");
        assert!(turn.question.contains("clave foránea"));
        assert!(turn.feedback.contains("integridad referencial"));
        assert_eq!(turn.strengths.len(), 2);
        assert_eq!(turn.improvements.len(), 2);
        assert_eq!(turn.example_answer, "");
    }

    #[test]
    fn cut_before_question_is_rejected_and_cut_inside_list_closes_list() {
        assert!(parse_simulation_turn(r#"{"action":"follow_up","question":"¿Qué es un ín"#).is_err());
        let turn = parse_simulation_turn(
            r#"{"action":"next_topic","question":"¿Y bien?","feedback":"ok","strengths":["uno","do"#
        ).unwrap();
        assert_eq!(turn.question, "¿Y bien?");
        assert_eq!(turn.strengths, vec!["uno"]);
    }

    #[test]
    fn balanced_but_invalid_json_and_prose_are_rejected() {
        assert!(close_truncated_json("{\"action\": nope}").is_none());
        assert!(parse_simulation_turn("no soy json, soy prosa").is_err());
    }

    #[test]
    fn parses_valid_and_rejects_invalid_hints() {
        assert_eq!(
            parse_hint(r#"{"hint":"Think about the template used to create objects."}"#).unwrap(),
            "Think about the template used to create objects."
        );
        assert_eq!(
            parse_hint("```json\n{\"hint\":\"Pensá en el molde.\"}\n```").unwrap(),
            "Pensá en el molde."
        );
        assert!(parse_hint(r#"{"hint":"   "}"#).is_err());
        assert!(parse_hint("no json").is_err());
    }
}
