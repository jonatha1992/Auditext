//! Módulo del coach de IA: proveedores, prompts, streaming y sesión.

pub mod chain;
pub mod config;
pub mod history;
pub mod keys;
pub mod openai_http;
pub mod parser;
pub mod prompt;
pub mod provider;
pub mod session;
pub mod sse;

pub use chain::{ChainConfig, CoachEvent, ProviderChain};
pub use prompt::{AnswerLang, AssistMode, MAX_CONTEXT_CHARS, QuestionIntent};
pub use session::{CoachSession, CoachTurnRequest};

#[cfg(test)]
mod tests_parity;
#[cfg(test)]
mod tests_session;
