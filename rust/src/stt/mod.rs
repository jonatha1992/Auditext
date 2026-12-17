//! Módulo de reconocimiento de voz local (Vosk) y sesión en vivo.

pub mod config;
mod env;
mod material;
mod pipeline;
pub mod process;
pub mod session;
pub mod synthetic_pcm;

#[cfg(test)]
mod tests;
