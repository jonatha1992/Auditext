//! Cliente HTTP streaming para proveedores OpenAI-compatibles.

use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use reqwest::Client;

use super::config::{OpenAiProviderConfig, ProviderFlavor};
use super::keys::{KeyPool, collect_api_keys};
use super::provider::{
    CancelToken, ErrorKind, Provider, ProviderError, ProviderFuture, StreamRequest, classify_error,
    cooldown_for, is_socket_blocked_error, request_timeout_for,
};
use super::sse::{SseItem, SseParser};

const MIN_ATTEMPT_STREAMING: Duration = Duration::from_millis(50);
const SATURATION_BACKOFF: Duration = Duration::from_millis(1500);

pub struct OpenAiProvider {
    config: OpenAiProviderConfig,
    pool: KeyPool,
    client: Client,
    socket_blocked: AtomicBool,
}

impl OpenAiProvider {
    pub fn new(config: OpenAiProviderConfig, keys: Vec<String>) -> Result<Self, String> {
        let client = Client::builder()
            .connect_timeout(Duration::from_secs(10))
            .build()
            .map_err(|e| format!("No se pudo construir cliente HTTP: {e}"))?;
        let pool = KeyPool::new(config.name.clone(), keys);
        Ok(Self {
            config,
            pool,
            client,
            socket_blocked: AtomicBool::new(false),
        })
    }

    pub fn deepseek_from_env(
        dotenv: Option<&HashMap<String, String>>,
    ) -> Result<Self, String> {
        let cfg = OpenAiProviderConfig::deepseek(dotenv);
        let keys = collect_api_keys("DEEPSEEK_API_KEY", dotenv);
        Self::new(cfg, keys)
    }

    pub fn groq_from_env(dotenv: Option<&HashMap<String, String>>) -> Result<Self, String> {
        let cfg = OpenAiProviderConfig::groq(dotenv);
        let keys = collect_api_keys("GROQ_API_KEY", dotenv);
        Self::new(cfg, keys)
    }

    pub fn nvidia_from_env(dotenv: Option<&HashMap<String, String>>) -> Result<Self, String> {
        let cfg = OpenAiProviderConfig::nvidia(dotenv);
        let keys = collect_api_keys("NVIDIA_API_KEY", dotenv);
        Self::new(cfg, keys)
    }

    async fn single_request(
        &self,
        key: &str,
        req: &StreamRequest,
        timeout: Duration,
        on_chunk: &mut (dyn FnMut(&str) + Send),
    ) -> Result<String, ProviderError> {
        let url = format!("{}/chat/completions", self.config.base_url);
        let body = self
            .config
            .build_body(&req.prompt, req.system.as_deref(), req.max_tokens);
        let mut http_req = self
            .client
            .post(&url)
            .bearer_auth(key)
            .header("Accept", "text/event-stream")
            .json(&body);
        if let Some(ua) = &self.config.user_agent {
            http_req = http_req.header("User-Agent", ua);
        }

        let deadline = Instant::now() + timeout;
        let send_fut = http_req.send();
        let mut response = tokio::select! {
            biased;
            _ = req.cancel.cancelled() => return Err(ProviderError::cancelled(&self.config.name)),
            res = tokio::time::timeout(timeout, send_fut) => match res {
                Ok(Ok(resp)) => resp,
                Ok(Err(err)) => {
                    let detail = format!("{} conexión: {err}", self.config.name);
                    let mut pe = ProviderError::new(&self.config.name, classify_error(&detail), detail);
                    if self.config.flavor == ProviderFlavor::Groq && is_socket_blocked_error(&pe.detail) {
                        pe.socket_blocked = true;
                    }
                    return Err(pe);
                }
                Err(_) => {
                    return Err(ProviderError::new(
                        &self.config.name,
                        ErrorKind::Network,
                        format!("{} timeout esperando respuesta", self.config.name),
                    ));
                }
            }
        };

        let status = response.status();
        if !status.is_success() {
            let body_snippet = tokio::time::timeout(
                Duration::from_secs(2),
                response.text(),
            )
            .await
            .ok()
            .and_then(Result::ok)
            .map(|s| s.chars().take(300).collect::<String>())
            .unwrap_or_default();
            let detail = format!("{} HTTP {}: {body_snippet}", self.config.name, status.as_u16());
            return Err(ProviderError::new(
                &self.config.name,
                classify_error(&detail),
                detail,
            ));
        }

        let mut sse = SseParser::new();
        let mut accumulated = String::new();

        loop {
            if req.cancel.is_cancelled() {
                return Err(ProviderError::cancelled(&self.config.name));
            }
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return Err(ProviderError::new(
                    &self.config.name,
                    ErrorKind::Network,
                    "Se agotó el presupuesto del stream",
                ));
            }
            let chunk_res = tokio::select! {
                biased;
                _ = req.cancel.cancelled() => return Err(ProviderError::cancelled(&self.config.name)),
                res = tokio::time::timeout(remaining, response.chunk()) => res,
            };
            let maybe_bytes = match chunk_res {
                Ok(Ok(bytes)) => bytes,
                Ok(Err(err)) => {
                    let detail = format!("{} error leyendo stream: {err}", self.config.name);
                    return Err(ProviderError::new(
                        &self.config.name,
                        classify_error(&detail),
                        detail,
                    ));
                }
                Err(_) => {
                    return Err(ProviderError::new(
                        &self.config.name,
                        ErrorKind::Network,
                        "Se agotó el presupuesto del stream",
                    ));
                }
            };
            let Some(bytes) = maybe_bytes else {
                break;
            };
            let items = sse.push_bytes(&bytes).map_err(|e| {
                ProviderError::new(&self.config.name, ErrorKind::Permanent, e)
            })?;
            for item in items {
                match item {
                    SseItem::Delta(piece) => {
                        accumulated.push_str(&piece);
                        on_chunk(&piece);
                    }
                    SseItem::Done => break,
                }
            }
            if sse.is_done() {
                break;
            }
        }

        for item in sse
            .finish()
            .map_err(|e| ProviderError::new(&self.config.name, ErrorKind::Permanent, e))?
        {
            if let SseItem::Delta(piece) = item {
                accumulated.push_str(&piece);
                on_chunk(&piece);
            }
        }

        let trimmed = accumulated.trim();
        if trimmed.is_empty() {
            return Err(ProviderError::new(
                &self.config.name,
                ErrorKind::Network,
                format!("{} devolvió una respuesta vacía", self.config.name),
            ));
        }
        Ok(trimmed.to_string())
    }
}

impl Provider for OpenAiProvider {
    fn name(&self) -> &str {
        &self.config.name
    }

    fn model(&self) -> &str {
        &self.config.model
    }

    fn is_configured(&self) -> bool {
        self.pool.is_configured() && !self.socket_blocked.load(Ordering::SeqCst)
    }

    fn stream_generate<'a>(
        &'a self,
        req: StreamRequest,
        mut on_chunk: Box<dyn FnMut(&str) + Send + 'a>,
    ) -> ProviderFuture<'a> {
        Box::pin(async move {
            if self.socket_blocked.load(Ordering::SeqCst) {
                return Err(ProviderError::new(
                    &self.config.name,
                    ErrorKind::Permanent,
                    "Groq deshabilitado: socket bloqueado por firewall/antivirus",
                ));
            }
            if !self.pool.is_configured() {
                return Err(ProviderError::new(
                    &self.config.name,
                    ErrorKind::Auth,
                    format!("No hay claves {} configuradas", self.config.name),
                ));
            }

            let total_budget = req
                .budget
                .min(Duration::from_secs_f64(self.config.total_budget_secs));
            let deadline = Instant::now() + total_budget;
            let eff_tokens = self.config.effective_max_tokens(req.max_tokens);
            let base_timeout = request_timeout_for(
                eff_tokens,
                self.config.base_timeout_secs,
                self.config.max_timeout_secs,
            );

            let mut last_err: Option<ProviderError> = None;
            let mut saturated_only = true;

            loop {
                if req.cancel.is_cancelled() {
                    return Err(ProviderError::cancelled(&self.config.name));
                }
                let remaining = deadline.saturating_duration_since(Instant::now());
                if remaining < MIN_ATTEMPT_STREAMING {
                    break;
                }

                let keys = self.pool.available();
                if keys.is_empty() {
                    let wait = self.pool.time_until_available();
                    if wait.is_zero() || wait >= remaining.saturating_sub(MIN_ATTEMPT_STREAMING) {
                        break;
                    }
                    if !sleep_or_cancel(wait, &req.cancel).await {
                        return Err(ProviderError::cancelled(&self.config.name));
                    }
                    continue;
                }

                let mut progressed = false;
                for key in keys {
                    if req.cancel.is_cancelled() {
                        return Err(ProviderError::cancelled(&self.config.name));
                    }
                    let remaining = deadline.saturating_duration_since(Instant::now());
                    if remaining < MIN_ATTEMPT_STREAMING {
                        break;
                    }
                    progressed = true;
                    let attempt_timeout = base_timeout.min(remaining);
                    match self
                        .single_request(&key, &req, attempt_timeout, &mut *on_chunk)
                        .await
                    {
                        Ok(text) => {
                            self.pool.clear_cooldown(&key);
                            return Ok(text);
                        }
                        Err(err) => {
                            if err.kind == ErrorKind::Cancelled {
                                return Err(err);
                            }
                            if err.socket_blocked {
                                self.socket_blocked.store(true, Ordering::SeqCst);
                                return Err(err);
                            }
                            if err.kind != ErrorKind::Saturation {
                                saturated_only = false;
                            }
                            let kind = err.kind;
                            last_err = Some(err);
                            if kind == ErrorKind::Permanent {
                                return Err(last_err.unwrap());
                            }
                            eprintln!("[coach] {} cooldown kind={}", self.pool.label(&key), kind.as_str());
                            self.pool.mark_unavailable(&key, cooldown_for(kind));
                        }
                    }
                }

                if !progressed || !saturated_only || self.config.flavor == ProviderFlavor::DeepSeek
                {
                    break;
                }
                let remaining = deadline.saturating_duration_since(Instant::now());
                if remaining < MIN_ATTEMPT_STREAMING + SATURATION_BACKOFF {
                    break;
                }
                if !sleep_or_cancel(SATURATION_BACKOFF, &req.cancel).await {
                    return Err(ProviderError::cancelled(&self.config.name));
                }
            }

            Err(last_err.unwrap_or_else(|| {
                ProviderError::new(
                    &self.config.name,
                    ErrorKind::Network,
                    format!("{} sin claves disponibles dentro del presupuesto", self.config.name),
                )
            }))
        })
    }
}

async fn sleep_or_cancel(duration: Duration, cancel: &CancelToken) -> bool {
    tokio::select! {
        biased;
        _ = cancel.cancelled() => false,
        _ = tokio::time::sleep(duration) => true,
    }
}
