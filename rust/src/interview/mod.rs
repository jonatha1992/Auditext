pub mod mic;
pub mod parsing;
pub(crate) mod session;
pub mod simulation;

use crate::audio::sources::Source;
use crate::coach::{MAX_CONTEXT_CHARS, prompt::truncate_context};
use crate::rag::{SqliteMaterial, SubjectRef, resolve_prompt_context, select_context};
use crate::rag::catalog::{default_index_root, load_subject_material};

#[derive(Clone, Default)]
pub struct Preparation {
    pub role: String,
    pub notes: String,
    pub subject: Option<SubjectRef>,
    pub audio: Source,
}

impl Preparation {
    pub fn load_material(&self) -> Result<Option<SqliteMaterial>, String> {
        self.subject.as_ref().map(|subject| {
            load_subject_material(subject, &default_index_root())
                .map_err(|err| format!("No se pudo abrir el material de {}: {err}", subject.title))
        }).transpose()
    }

    pub fn context(&self, material: Option<&SqliteMaterial>, question: &str) -> String {
        let role: String = self.role.trim().chars().take(200).collect();
        let mut context = if role.is_empty() { String::new() } else { format!("Puesto o materia: {role}\n") };
        let budget = MAX_CONTEXT_CHARS.saturating_sub(context.chars().count());
        let selected = material.and_then(|m| resolve_prompt_context(m, question, budget));
        if let Some(selected) = selected {
            context.push_str(&selected);
        } else if !self.notes.trim().is_empty() {
            let selected = select_context(&self.notes, question, budget);
            context.push_str(if selected.is_empty() { self.notes.as_str() } else { &selected });
        }
        truncate_context(&context)
    }
}
