//! Cadena de proveedores de IA con fallback, reintentos y eventos de turno.

use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use super::keys::load_dotenv_map;
use super::openai_http::OpenAiProvider;
use super::parser::{CoachAssist, StreamingDiff, parse_assist, parse_assist_lines};
use super::provider::{
    CancelToken, ErrorKind, Provider, ProviderError, StreamRequest,
};

const MIN_PROVIDER_BUDGET: Duration = Duration::from_secs(4);

#[derive(Debug, Clone)]
pub struct ChainConfig {
    pub turn_budget: Duration,
    pub provider_budget: Duration,
    pub provider_cooldown: Duration,
}

impl Default for ChainConfig {
    fn default() -> Self {
        Self {
            turn_budget: Duration::from_secs(20),
            provider_budget: Duration::from_secs(12),
            provider_cooldown: Duration::from_secs(20),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum CoachEvent {
    AnswerDelta {
        turn_id: u64,
        chunk: String,
    },
    IdeasUpdated {
        turn_id: u64,
        ideas: Vec<String>,
    },
    DetailsDelta {
        turn_id: u64,
        chunk: String,
    },
    TurnCompleted {
        turn_id: u64,
        provider: String,
        ttft_ms: Option<u64>,
        total_ms: u64,
    },
    TurnFailed {
        turn_id: u64,
        reason: String,
    },
    TurnCancelled {
        turn_id: u64,
    },
}

#[derive(Debug, Clone)]
pub struct TurnOutcome {
    pub assist: CoachAssist,
}

#[derive(Default)]
struct ProviderHealth {
    disabled: HashSet<String>,
    cooldowns: HashMap<String, Instant>,
}

impl ProviderHealth {
    fn is_unavailable(&mut self, name: &str) -> bool {
        if self.disabled.contains(name) {
            return true;
        }
        if let Some(&until) = self.cooldowns.get(name) {
            if Instant::now() < until {
                return true;
            }
            self.cooldowns.remove(name);
        }
        false
    }

    fn mark_failed(&mut self, name: &str, kind: ErrorKind, cooldown: Duration) {
        match kind {
            ErrorKind::Auth | ErrorKind::Permanent => {
                self.disabled.insert(name.to_string());
                self.cooldowns.remove(name);
            }
            ErrorKind::Saturation | ErrorKind::RateLimit | ErrorKind::Network => {
                if !self.disabled.contains(name) {
                    self.cooldowns
                        .insert(name.to_string(), Instant::now() + cooldown);
                }
            }
            ErrorKind::Cancelled => {}
        }
    }
}

pub struct ProviderChain {
    providers: Vec<Arc<dyn Provider>>,
    config: ChainConfig,
    health: Mutex<ProviderHealth>,
}

impl ProviderChain {
    pub fn new(providers: Vec<Arc<dyn Provider>>, config: ChainConfig) -> Self {
        Self {
            providers,
            config,
            health: Mutex::new(ProviderHealth::default()),
        }
    }

    /// Build the canonical Python order: DeepSeek -> Groq -> NVIDIA.
    pub fn from_env(dotenv_path: Option<&Path>, config: ChainConfig) -> Result<Self, String> {
        let dotenv = dotenv_path.map(load_dotenv_map);
        let map_ref = dotenv.as_ref();
        let mut providers: Vec<Arc<dyn Provider>> = Vec::new();

        let deepseek = OpenAiProvider::deepseek_from_env(map_ref)?;
        if deepseek.is_configured() {
            providers.push(Arc::new(deepseek));
        }
        let groq = OpenAiProvider::groq_from_env(map_ref)?;
        if groq.is_configured() {
            providers.push(Arc::new(groq));
        }
        let nvidia = OpenAiProvider::nvidia_from_env(map_ref)?;
        if nvidia.is_configured() {
            providers.push(Arc::new(nvidia));
        }
        Ok(Self::new(providers, config))
    }

    pub fn configured_names(&self) -> Vec<String> {
        self.providers
            .iter()
            .filter(|p| p.is_configured())
            .map(|p| p.name().to_string())
            .collect()
    }

    pub async fn stream_turn<F>(
        &self,
        turn_id: u64,
        prompt: String,
        max_tokens: u32,
        cancel: CancelToken,
        active_turn_id: &AtomicU64,
        mut on_event: F,
    ) -> Result<TurnOutcome, ProviderError>
    where
        F: FnMut(CoachEvent) + Send,
    {
        let started = Instant::now();
        let deadline = started + self.config.turn_budget;
        let mut last_err: Option<ProviderError> = None;

        for provider in &self.providers {
            if cancel.is_cancelled() || active_turn_id.load(Ordering::SeqCst) != turn_id {
                on_event(CoachEvent::TurnCancelled { turn_id });
                return Err(ProviderError::cancelled(provider.name()));
            }
            if !provider.is_configured() {
                continue;
            }
            {
                let mut health = self.health.lock().unwrap_or_else(|e| e.into_inner());
                if health.is_unavailable(provider.name()) {
                    continue;
                }
            }

            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining < MIN_PROVIDER_BUDGET && last_err.is_some() {
                break;
            }
            let provider_budget = self.config.provider_budget.min(remaining);
            if provider_budget.is_zero() {
                break;
            }

            let req = StreamRequest {
                prompt: prompt.clone(),
                system: None,
                max_tokens,
                budget: provider_budget,
                cancel: cancel.clone(),
            };

            let mut raw_buf = String::new();
            let mut diff = StreamingDiff::default();
            let mut first_token_ms: Option<u64> = None;
            let provider_start = Instant::now();

            let result = provider
                .stream_generate(
                    req,
                    Box::new(|piece: &str| {
                        if cancel.is_cancelled() || active_turn_id.load(Ordering::SeqCst) != turn_id
                        {
                            return;
                        }
                        if first_token_ms.is_none() && !piece.is_empty() {
                            first_token_ms = Some(provider_start.elapsed().as_millis() as u64);
                        }
                        raw_buf.push_str(piece);
                        if let Some(renderable) = renderable_prefix(&raw_buf)
                            && let Some(assist) = parse_assist_lines(renderable, true)
                        {
                            emit_diff(turn_id, &mut diff, &assist, &mut on_event);
                        }
                    }),
                )
                .await;

            match result {
                Ok(full_text) => {
                    if cancel.is_cancelled() || active_turn_id.load(Ordering::SeqCst) != turn_id {
                        on_event(CoachEvent::TurnCancelled { turn_id });
                        return Err(ProviderError::cancelled(provider.name()));
                    }
                    let Some(mut assist) = parse_assist(&full_text, false) else {
                        let err = ProviderError::new(
                            provider.name(),
                            ErrorKind::Network,
                            "salida sin formato R/A/P/I ni JSON válido",
                        );
                        last_err = Some(err);
                        continue;
                    };
                    assist.provider = provider.name().to_string();
                    emit_diff(turn_id, &mut diff, &assist, &mut on_event);
                    let total_ms = started.elapsed().as_millis() as u64;
                    eprintln!(
                        "[coach] turn={} provider={} model={} ttft_ms={:?} total_ms={}",
                        turn_id,
                        provider.name(),
                        provider.model(),
                        first_token_ms,
                        total_ms
                    );
                    on_event(CoachEvent::TurnCompleted {
                        turn_id,
                        provider: provider.name().to_string(),
                        ttft_ms: first_token_ms,
                        total_ms,
                    });
                    return Ok(TurnOutcome { assist });
                }
                Err(err) => {
                    if err.kind == ErrorKind::Cancelled
                        || cancel.is_cancelled()
                        || active_turn_id.load(Ordering::SeqCst) != turn_id
                    {
                        on_event(CoachEvent::TurnCancelled { turn_id });
                        return Err(ProviderError::cancelled(provider.name()));
                    }
                    eprintln!(
                        "[coach] turn={} provider={} failed kind={}",
                        turn_id,
                        provider.name(),
                        err.kind.as_str()
                    );
                    {
                        let mut health = self.health.lock().unwrap_or_else(|e| e.into_inner());
                        health.mark_failed(provider.name(), err.kind, self.config.provider_cooldown);
                    }
                    last_err = Some(err);
                }
            }
        }

        let err = last_err.unwrap_or_else(|| {
            ProviderError::new(
                "Coach",
                ErrorKind::Auth,
                "No hay proveedor configurado (DeepSeek/Groq/NVIDIA)",
            )
        });
        if !cancel.is_cancelled() && active_turn_id.load(Ordering::SeqCst) == turn_id {
            on_event(CoachEvent::TurnFailed {
                turn_id,
                reason: err.user_reason(),
            });
        }
        Err(err)
    }

    pub async fn complete_raw(
        &self,
        prompt: String,
        max_tokens: u32,
        cancel: CancelToken,
    ) -> Result<String, String> {
        let started = Instant::now();
        let deadline = started + self.config.turn_budget;
        let mut last_err: Option<ProviderError> = None;

        for provider in &self.providers {
            if cancel.is_cancelled() {
                return Err("Turno cancelado".into());
            }
            if !provider.is_configured() {
                continue;
            }
            {
                let mut health = self.health.lock().unwrap_or_else(|e| e.into_inner());
                if health.is_unavailable(provider.name()) {
                    continue;
                }
            }
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining < MIN_PROVIDER_BUDGET && last_err.is_some() {
                break;
            }
            let provider_budget = self.config.provider_budget.min(remaining);
            if provider_budget.is_zero() {
                break;
            }
            let req = StreamRequest {
                prompt: prompt.clone(),
                system: None,
                max_tokens,
                budget: provider_budget,
                cancel: cancel.clone(),
            };
            match provider.stream_generate(req, Box::new(|_: &str| {})).await {
                Ok(full_text) if !full_text.trim().is_empty() => return Ok(full_text),
                Ok(_) => {
                    last_err = Some(ProviderError::new(
                        provider.name(),
                        ErrorKind::Network,
                        "respuesta vacía",
                    ));
                }
                Err(err) => {
                    if err.kind == ErrorKind::Cancelled || cancel.is_cancelled() {
                        return Err("Turno cancelado".into());
                    }
                    let mut health = self.health.lock().unwrap_or_else(|e| e.into_inner());
                    health.mark_failed(provider.name(), err.kind, self.config.provider_cooldown);
                    last_err = Some(err);
                }
            }
        }
        Err(last_err
            .map(|e| e.user_reason())
            .unwrap_or_else(|| "No hay proveedor configurado (DeepSeek/Groq/NVIDIA)".into()))
    }
}

fn renderable_prefix(raw: &str) -> Option<&str> {
    let end = raw.rfind(|c: char| c.is_whitespace())?;
    let slice = &raw[..end];
    let last_line = slice.rsplit('\n').next().unwrap_or(slice);
    if last_line.matches("**").count() % 2 == 1 {
        let safe_end = slice.rfind("**")?;
        return (!slice[..safe_end].is_empty()).then_some(&slice[..safe_end]);
    }
    (!slice.is_empty()).then_some(slice)
}

fn emit_diff<F>(turn_id: u64, diff: &mut StreamingDiff, assist: &CoachAssist, on_event: &mut F)
where
    F: FnMut(CoachEvent),
{
    let update = diff.apply(assist);
    if let Some(chunk) = update.answer_delta {
        on_event(CoachEvent::AnswerDelta { turn_id, chunk });
    }
    if let Some(chunk) = update.details_delta {
        on_event(CoachEvent::DetailsDelta { turn_id, chunk });
    }
    if let Some(ideas) = update.ideas_updated {
        on_event(CoachEvent::IdeasUpdated { turn_id, ideas });
    }
}
