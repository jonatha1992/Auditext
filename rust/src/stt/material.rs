//! Carga de material activo y fuente de audio guardada para la sesión STT.

use std::path::PathBuf;

use crate::audio::sources::Source;
use crate::config::ResolverConfig;
use crate::domain::events::UiEvent;
use crate::rag::catalog::{
    DEFAULT_PROFILE, load_subject_material, local_subjects, resolve_initial_subject,
};
use crate::rag::{SqliteMaterial, SubjectRef};

pub(super) struct SessionMaterial {
    root: PathBuf,
    config: ResolverConfig,
    subjects: Vec<SubjectRef>,
    pub current: Option<SqliteMaterial>,
}

impl SessionMaterial {
    pub fn load(root: PathBuf, publish: impl Fn(UiEvent)) -> Self {
        let subjects = local_subjects(DEFAULT_PROFILE, Some(&root));
        let config = ResolverConfig::load(&ResolverConfig::path(&root)).unwrap_or_else(|err| {
            publish(UiEvent::StatusNotice {
                status: None,
                detail: format!("No se pudo leer la configuración guardada: {err}"),
            });
            ResolverConfig::default()
        });
        let mut state = Self { root, config, subjects, current: None };
        publish(UiEvent::SubjectsLoaded(state.subjects.clone()));
        if let Some(subject) =
            resolve_initial_subject(&state.subjects, state.config.subject_id.as_deref())
        {
            match load_subject_material(subject, &state.root) {
                Ok(material) => {
                    state.current = Some(material);
                    publish(UiEvent::SubjectSelected(subject.clone()));
                }
                Err(err) => publish(UiEvent::StatusNotice {
                    status: None,
                    detail: format!("No se pudo cargar el material de {}: {err}", subject.title),
                }),
            }
        }
        state
    }

    pub fn select(&mut self, id: &str) -> Result<SubjectRef, String> {
        let subject = self
            .subjects
            .iter()
            .find(|subject| subject.id == id)
            .ok_or_else(|| "La materia ya no está disponible.".to_string())?;
        let material = load_subject_material(subject, &self.root)
            .map_err(|err| format!("No se pudo cargar el material de {}: {err}", subject.title))?;
        let config = ResolverConfig { subject_id: Some(subject.id.clone()), ..self.config.clone() };
        config.save(&ResolverConfig::path(&self.root))
            .map_err(|err| format!("No se pudo guardar la materia: {err}"))?;
        self.config = config;
        self.current = Some(material);
        Ok(subject.clone())
    }

    pub fn reload(&mut self) -> Vec<SubjectRef> {
        self.subjects = local_subjects(DEFAULT_PROFILE, Some(&self.root));
        self.subjects.clone()
    }

    pub fn audio_source(&self) -> &Source {
        &self.config.audio_source
    }

    pub fn save_audio_source(&mut self, source: Source) -> Result<(), String> {
        self.config.audio_source = source;
        self.config.save(&ResolverConfig::path(&self.root))
            .map_err(|err| format!("No se pudo guardar la fuente de audio: {err}"))
    }
}
