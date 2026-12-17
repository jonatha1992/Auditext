//! Máquina de estados, prompts y proveedor IA para el simulador de entrevistas.

use std::path::Path;
use std::time::Duration;

use tokio::runtime::Builder;

use crate::coach::chain::{ChainConfig, ProviderChain};
use crate::coach::provider::CancelToken;
use crate::interview::parsing::{SimulationTurn, parse_hint, parse_simulation_turn};

pub const MAX_OUTPUT_TOKENS: u32 = 1200;
pub const TURN_ATTEMPTS: usize = 2;
pub const RETRY_INSTRUCTION: &str = "Your previous reply was not valid JSON: it was cut off before the closing brace. Answer again with ONE compact JSON object, no code fence, no line breaks inside strings, and keep feedback and example_answer under 40 words each.";
const SPANISH_ORAL_STYLE: &str = "Respondé en español natural rioplatense, claro, directo y hablado.";

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum SimulationType {
    #[default]
    Interview,
    Academic,
}

impl SimulationType {
    pub const ALL: [Self; 2] = [Self::Interview, Self::Academic];
    pub fn label(self) -> &'static str {
        match self {
            Self::Interview => "Entrevista laboral",
            Self::Academic => "Práctica oral académica",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SimState {
    Ready,
    WaitingAnswer,
    Completed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Speaker {
    Interviewer,
    Candidate,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ChatEntry {
    pub speaker: Speaker,
    pub text: String,
    pub turn_index: Option<usize>,
}

pub struct SimulationSession {
    pub context: String,
    pub max_questions: usize,
    pub sim_type: SimulationType,
    pub state: SimState,
    pub question_count: usize,
    pub history: Vec<ChatEntry>,
    pub turns: Vec<SimulationTurn>,
}

impl SimulationSession {
    pub fn new(context: String, max_questions: usize, sim_type: SimulationType) -> Self {
        let clean = context.trim();
        Self {
            context: if clean.is_empty() { "General job interview".into() } else { clean.to_owned() },
            max_questions: max_questions.clamp(1, 12),
            sim_type,
            state: SimState::Ready,
            question_count: 0,
            history: Vec::new(),
            turns: Vec::new(),
        }
    }

    pub fn start(&mut self, generate: &mut impl FnMut(&str) -> Result<String, String>) -> Result<SimulationTurn, String> {
        if self.state != SimState::Ready {
            return Err("La simulación ya comenzó.".into());
        }
        let turn = self.request_turn("", "", generate)?;
        if turn.action == "finish" {
            return Err("El primer turno debe incluir una pregunta.".into());
        }
        self.question_count = 1;
        self.state = SimState::WaitingAnswer;
        let idx = self.turns.len();
        self.history.push(ChatEntry { speaker: Speaker::Interviewer, text: turn.question.clone(), turn_index: Some(idx) });
        self.turns.push(turn.clone());
        Ok(turn)
    }

    pub fn submit_answer(&mut self, answer: &str, generate: &mut impl FnMut(&str) -> Result<String, String>) -> Result<SimulationTurn, String> {
        if self.state != SimState::WaitingAnswer {
            return Err("La simulación no está esperando respuesta.".into());
        }
        let clean = answer.trim();
        if clean.is_empty() {
            return Err("La respuesta no puede estar vacía.".into());
        }
        let mark = self.history.len();
        self.history.push(ChatEntry { speaker: Speaker::Candidate, text: clean.to_owned(), turn_index: None });
        let mut turn = match self.request_turn(clean, "", generate) {
            Ok(t) => t,
            Err(err) => {
                self.history.truncate(mark);
                return Err(err);
            }
        };
        if turn.action != "finish" && self.was_asked(&turn.question) {
            let avoid = turn.question.clone();
            turn = match self.request_turn(clean, &avoid, generate) {
                Ok(t) => t,
                Err(err) => {
                    self.history.truncate(mark);
                    return Err(err);
                }
            };
            if turn.action != "finish" && self.was_asked(&turn.question) {
                turn.action = "finish".into();
                turn.question.clear();
            }
        }
        Ok(self.commit_turn(turn))
    }

    pub fn skip_mastered_question(&mut self, generate: &mut impl FnMut(&str) -> Result<String, String>) -> Result<SimulationTurn, String> {
        if self.state != SimState::WaitingAnswer {
            return Err("La simulación no está esperando respuesta.".into());
        }
        let current = self.last_interviewer_question();
        let mut turn = self.request_turn("", &current, generate)?;
        if turn.action != "finish" && self.was_asked(&turn.question) {
            turn.action = "finish".into();
            turn.question.clear();
        }
        Ok(self.commit_turn(turn))
    }

    pub fn hint(&self, generate: &mut impl FnMut(&str) -> Result<String, String>) -> Result<String, String> {
        if self.state != SimState::WaitingAnswer {
            return Err("La simulación no está esperando respuesta.".into());
        }
        let current = self.last_interviewer_question();
        let prompt = format!(
            "You are an oral exam professor. Give one short conceptual hint in Spanish.\n{SPANISH_ORAL_STYLE}\nDo not state the answer and do not ask another question.\nStudy material:\n{}\nCurrent question: {current}\nReturn only valid JSON: {{\"hint\":\"\"}}",
            self.context
        );
        let raw = generate(&prompt)?;
        parse_hint(&raw)
    }

    pub fn finish(&mut self) -> String {
        self.state = SimState::Completed;
        self.report()
    }

    pub fn report(&self) -> String {
        let strengths = self.unique_items(|t| &t.strengths);
        let improvements = self.unique_items(|t| &t.improvements);
        let mut lines = vec!["Simulacro finalizado.".to_owned()];
        if !strengths.is_empty() {
            lines.push(format!("Fortalezas: {}", strengths.join("; ")));
        }
        if !improvements.is_empty() {
            lines.push(format!("Para mejorar: {}", improvements.join("; ")));
            lines.push(format!("Recomendación: practicá otra respuesta enfocándote en {}.", improvements[0]));
        }
        if strengths.is_empty() && improvements.is_empty() {
            lines.push("Completá al menos una respuesta para recibir una devolución.".into());
        }
        lines.join("\n")
    }

    pub fn format_transcript(&self) -> String {
        let mut lines = vec![format!("Simulacro — {}", self.sim_type.label()), String::new()];
        for item in &self.history {
            let tag = match item.speaker {
                Speaker::Interviewer => "Entrevistador",
                Speaker::Candidate => "Candidato",
            };
            lines.push(format!("{tag}: {}", item.text));
        }
        lines.push(String::new());
        lines.push(self.report());
        lines.join("\n")
    }

    fn commit_turn(&mut self, mut turn: SimulationTurn) -> SimulationTurn {
        if self.question_count >= self.max_questions {
            turn.action = "finish".into();
            turn.question.clear();
        }
        let idx = self.turns.len();
        if turn.action == "finish" {
            self.state = SimState::Completed;
        } else {
            self.question_count += 1;
            self.state = SimState::WaitingAnswer;
            self.history.push(ChatEntry { speaker: Speaker::Interviewer, text: turn.question.clone(), turn_index: Some(idx) });
        }
        self.turns.push(turn.clone());
        turn
    }

    fn last_interviewer_question(&self) -> String {
        self.history.iter().rev().find(|e| e.speaker == Speaker::Interviewer).map(|e| e.text.clone()).unwrap_or_default()
    }

    fn unique_items(&self, pick: impl Fn(&SimulationTurn) -> &[String]) -> Vec<String> {
        let mut out = Vec::new();
        for turn in &self.turns {
            for item in pick(turn) {
                if !out.contains(item) && out.len() < 6 {
                    out.push(item.clone());
                }
            }
        }
        out
    }

    fn was_asked(&self, question: &str) -> bool {
        let key = question_key(question);
        !key.is_empty() && self.history.iter().any(|e| e.speaker == Speaker::Interviewer && question_key(&e.text) == key)
    }

    fn request_turn(&self, answer: &str, avoid_question: &str, generate: &mut impl FnMut(&str) -> Result<String, String>) -> Result<SimulationTurn, String> {
        let prompt = self.build_prompt(answer, avoid_question);
        let mut last_err = String::new();
        for attempt in 0..TURN_ATTEMPTS {
            let full = if attempt == 0 { prompt.clone() } else { format!("{prompt}\n{RETRY_INSTRUCTION}") };
            let raw = generate(&full)?;
            match parse_simulation_turn(&raw) {
                Ok(turn) => return Ok(turn),
                Err(err) => last_err = err,
            }
        }
        Err(last_err)
    }

    fn build_prompt(&self, answer: &str, avoid_question: &str) -> String {
        let start = self.history.len().saturating_sub(10);
        let history = self.history[start..].iter().map(|e| {
            let r = match e.speaker { Speaker::Interviewer => "INTERVIEWER", Speaker::Candidate => "CANDIDATE" };
            format!("{r}: {}", e.text)
        }).collect::<Vec<_>>().join("\n");
        let stage = if answer.is_empty() { "Ask the opening question" } else { "Evaluate the answer and choose the next action" };
        let (role, participant) = match self.sim_type {
            SimulationType::Academic => ("You are an oral exam professor conducting academic practice. Ask only about the supplied study material, evaluate conceptual correctness, and identify omissions or confusion.", "student"),
            SimulationType::Interview => ("You conduct a realistic job interview simulation. Cover relevant competencies and professional experience.", "candidate"),
        };
        let lower = answer.to_lowercase();
        let teaching = if self.sim_type == SimulationType::Academic && ["no lo sé", "no lo se", "explicame", "explain"].iter().any(|m| lower.contains(m)) {
            "The student explicitly does not know. Teach the concept clearly in feedback, provide a concrete example_answer, and ask one easier follow-up question to check understanding."
        } else { "" };
        let avoid = if avoid_question.is_empty() { String::new() } else { format!("The proposed question was already asked: '{avoid_question}'. Generate a different question.") };
        format!(
            "{role}\nBe proactive: cover relevant topics and advance the simulation.\nBe reactive: use the {participant}'s actual answer to decide whether to follow up, change topic, or finish.\nAsk exactly one concise question at a time in Spanish. Do not repeat covered questions.\n{SPANISH_ORAL_STYLE}\n\nContext and study material:\n{}\n\nRecent conversation:\n{}\n\nTask: {stage}.\n{teaching}\n{avoid}\nReturn only valid JSON with this exact shape:\n{{\"action\":\"follow_up|next_topic|finish\",\"question\":\"\",\"feedback\":\"brief private feedback\",\"strengths\":[\"\"],\"improvements\":[\"\"],\"example_answer\":\"\"}}\nFor the opening turn use next_topic, leave feedback lists and example_answer empty, and ask a question.\nUse finish only when the interview has enough evidence. A finish response must have an empty question.",
            self.context,
            if history.is_empty() { "(no turns yet)" } else { &history },
        )
    }
}

pub fn generate_with_chain(dotenv: Option<&Path>, prompt: &str) -> Result<String, String> {
    let config = ChainConfig {
        turn_budget: Duration::from_secs(40),
        provider_budget: Duration::from_secs(18),
        provider_cooldown: Duration::from_secs(20),
    };
    let chain = ProviderChain::from_env(dotenv, config)?;
    let rt = Builder::new_current_thread().enable_all().build().map_err(|e| format!("No se pudo iniciar runtime: {e}"))?;
    rt.block_on(chain.complete_raw(prompt.to_owned(), MAX_OUTPUT_TOKENS, CancelToken::new()))
}

fn question_key(question: &str) -> String {
    question.to_lowercase().split(|c: char| !c.is_alphanumeric()).filter(|w| !w.is_empty()).collect::<Vec<_>>().join(" ")
}

#[cfg(test)]
mod tests {
    use std::cell::{Cell, RefCell};
    use std::collections::VecDeque;

    use super::*;

    const OPENING: &str = r#"{"action":"next_topic","question":"¿Qué es una clave primaria?","feedback":"","strengths":[],"improvements":[],"example_answer":""}"#;
    const NEXT_TURN: &str = r#"{"action":"next_topic","question":"¿Y un índice para qué sirve?","feedback":"Bien.","strengths":["claridad"],"improvements":[],"example_answer":"Un índice acelera la búsqueda."}"#;
    const TRUNCATED: &str = "{\"action\":\"follow_up\",\"question\":\"¿Qué diferencia hay entre una clave primaria y una clave foránea?\",\"feedback\":\"Faltó integridad referencial.\",\"strengths\":[\"Unicidad\"],\"improvements\":[\"Integridad referencial\"],\"example_answer\":\"La clave forá";

    fn seq(items: &[&str]) -> impl FnMut(&str) -> Result<String, String> {
        let mut queue: VecDeque<String> = items.iter().map(|s| (*s).to_owned()).collect();
        move |_| queue.pop_front().ok_or_else(|| "sin salidas".to_owned())
    }

    #[test]
    fn starts_reacts_formats_and_rejects_empty_answer() {
        const { assert!(MAX_OUTPUT_TOKENS >= 1200) };
        let prompts = RefCell::new(Vec::new());
        let mut out = seq(&[
            r#"{"action":"next_topic","question":"Describe a challenge.","feedback":"","strengths":[],"improvements":[]}"#,
            r#"{"action":"follow_up","question":"What was the measurable result?","feedback":"Good structure.","strengths":["clear context"],"improvements":["add metrics"]}"#,
        ]);
        let mut run = |p: &str| { prompts.borrow_mut().push(p.to_owned()); out(p) };
        let mut s = SimulationSession::new("Backend developer role".into(), 4, SimulationType::Interview);
        assert_eq!(s.start(&mut run).unwrap().question, "Describe a challenge.");
        assert!(s.state == SimState::WaitingAnswer && prompts.borrow()[0].contains("Backend developer role"));
        assert!(s.submit_answer("   ", &mut run).is_err() && prompts.borrow().len() == 1);
        let t2 = s.submit_answer("I reduced processing time.", &mut run).unwrap();
        assert!(t2.action == "follow_up" && s.question_count == 2);
        assert!(s.report().contains("Recomendación:") && s.format_transcript().contains("Candidato: I reduced processing time."));
    }

    #[test]
    fn academic_prompts_teaching_and_hint_keep_session_state() {
        let prompts = RefCell::new(Vec::new());
        let mut out = seq(&[
            r#"{"action":"next_topic","question":"¿Qué es equifinalidad?","feedback":"","strengths":[],"improvements":[],"example_answer":""}"#,
            r#"{"hint":"Pensá en el estado inicial y el resultado."}"#,
            r#"{"action":"follow_up","question":"¿Podés decirlo con tus palabras?","feedback":"Mismo resultado desde inicios distintos.","strengths":[],"improvements":["Distinguir inicio"],"example_answer":"Un sistema equifinal llega al mismo resultado."}"#,
        ]);
        let mut run = |p: &str| { prompts.borrow_mut().push(p.to_owned()); out(p) };
        let mut s = SimulationSession::new("Teoría general de sistemas".into(), 6, SimulationType::Academic);
        s.start(&mut run).unwrap();
        assert!(prompts.borrow()[0].contains("oral exam professor") && prompts.borrow()[0].contains("correctness"));
        assert!(s.hint(&mut run).unwrap().contains("estado inicial"));
        assert!(s.question_count == 1 && s.state == SimState::WaitingAnswer);
        s.submit_answer("No lo sé. Explicame el concepto y mostrame un ejemplo.", &mut run).unwrap();
        let last = prompts.borrow().last().unwrap().to_lowercase();
        assert!(last.contains("teach the concept") && last.contains("easier follow-up"));
    }

    #[test]
    fn skip_mastered_and_duplicate_regeneration() {
        let mut run = seq(&[
            r#"{"action":"next_topic","question":"¿Qué es homeostasis?","feedback":"","strengths":[],"improvements":[]}"#,
            r#"{"action":"next_topic","question":"¿Qué es equifinalidad?","feedback":"","strengths":[],"improvements":[]}"#,
            r#"{"action":"follow_up","question":"¿Qué es equifinalidad?","feedback":"Bien.","strengths":[],"improvements":[]}"#,
            r#"{"action":"next_topic","question":"¿Cómo se vincula con entropía?","feedback":"Bien.","strengths":[],"improvements":[]}"#,
        ]);
        let mut s = SimulationSession::new("TGS".into(), 6, SimulationType::Academic);
        s.start(&mut run).unwrap();
        assert_eq!(s.skip_mastered_question(&mut run).unwrap().question, "¿Qué es equifinalidad?");
        assert!(s.question_count == 2 && !s.history.iter().any(|e| e.speaker == Speaker::Candidate));
        assert!(s.submit_answer("Es llegar al mismo fin.", &mut run).unwrap().question.contains("entropía"));
    }

    #[test]
    fn finishes_at_limit_and_report_is_read_only() {
        let mut run = seq(&[OPENING, NEXT_TURN]);
        let mut s = SimulationSession::new("Role".into(), 1, SimulationType::Interview);
        s.start(&mut run).unwrap();
        let _ = s.report();
        assert_eq!(s.state, SimState::WaitingAnswer);
        let end = s.submit_answer("My answer", &mut run).unwrap();
        assert!(end.action == "finish" && end.question.is_empty() && s.state == SimState::Completed);
        let mut s2 = SimulationSession::new("Role".into(), 4, SimulationType::Interview);
        s2.start(&mut seq(&[OPENING])).unwrap();
        assert!(s2.finish().contains("Simulacro finalizado") && s2.state == SimState::Completed);
    }

    #[test]
    fn survives_truncation_retries_once_and_rolls_back_failed_turn() {
        let mut s = SimulationSession::new("Bases de datos".into(), 6, SimulationType::Academic);
        let mut g1 = seq(&[OPENING, TRUNCATED, NEXT_TURN]);
        s.start(&mut g1).unwrap();
        let t = s.submit_answer("Identifica una fila.", &mut g1).unwrap();
        assert!(t.question.contains("clave foránea"));
        assert_eq!(s.submit_answer("Apunta a otra tabla.", &mut g1).unwrap().action, "next_topic");
        assert_eq!(s.question_count, 3);

        let prompts = RefCell::new(Vec::new());
        let mut out = seq(&[OPENING, "basura", NEXT_TURN]);
        let mut g2 = |p: &str| { prompts.borrow_mut().push(p.to_owned()); out(p) };
        let mut s2 = SimulationSession::new("BD".into(), 6, SimulationType::Interview);
        s2.start(&mut g2).unwrap();
        assert_eq!(s2.submit_answer("Respuesta", &mut g2).unwrap().question, "¿Y un índice para qué sirve?");
        assert_eq!(prompts.borrow().len(), 3);
        assert!(prompts.borrow()[2].contains(RETRY_INSTRUCTION));

        let calls = Cell::new(0usize);
        let mut out3 = seq(&[OPENING, "basura", "basura", NEXT_TURN]);
        let mut g3 = |p: &str| { calls.set(calls.get() + 1); out3(p) };
        let mut s3 = SimulationSession::new("BD".into(), 6, SimulationType::Interview);
        s3.start(&mut g3).unwrap();
        assert!(s3.submit_answer("Identifica una fila.", &mut g3).is_err());
        assert_eq!(calls.get(), 1 + TURN_ATTEMPTS);
        assert_eq!(s3.state, SimState::WaitingAnswer);
        assert!(s3.submit_answer("Identifica una fila.", &mut g3).is_ok());
        let cand: Vec<_> = s3.history.iter().filter(|e| e.speaker == Speaker::Candidate).collect();
        assert_eq!(cand.len(), 1);
    }
}
