//! Módulo de detección de preguntas y seguimiento de turnos hablados.

pub mod classifier;
pub mod elliptical;
mod patterns;
pub mod rules;
pub mod spoken_metrics;
pub mod tracker;

pub use classifier::{
    CLASSIFIER_TIMEOUT, ClassifierBackend, GroqQuestionClassifier, QuestionClassifier,
};
pub use tracker::{DetectedTurn, TurnAction, TurnTracker};

#[cfg(test)]
mod tests;
