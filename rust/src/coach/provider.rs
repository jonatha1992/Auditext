//! Trait de proveedor y clasificación de errores transitorios o permanentes.

use std::fmt;
use std::future::Future;
use std::pin::Pin;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use tokio::sync::Notify;

use super::prompt::AssistMode;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ErrorKind {
    Saturation,
    RateLimit,
    Auth,
    Network,
    Permanent,
    Cancelled,
}

impl ErrorKind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Saturation => "saturacion",
            Self::RateLimit => "cuota",
            Self::Auth => "auth",
            Self::Network => "red",
            Self::Permanent => "permanente",
            Self::Cancelled => "cancelado",
        }
    }
}

#[derive(Debug, Clone)]
pub struct ProviderError {
    pub provider: String,
    pub kind: ErrorKind,
    pub detail: String,
    pub socket_blocked: bool,
}

impl ProviderError {
    pub fn new(provider: impl Into<String>, kind: ErrorKind, detail: impl Into<String>) -> Self {
        Self {
            provider: provider.into(),
            kind,
            detail: detail.into(),
            socket_blocked: false,
        }
    }

    pub fn cancelled(provider: impl Into<String>) -> Self {
        Self::new(provider, ErrorKind::Cancelled, "turno cancelado")
    }

    pub fn user_reason(&self) -> String {
        match self.kind {
            ErrorKind::Saturation => format!(
                "{} saturado ahora mismo; repetí la pregunta en unos segundos",
                self.provider
            ),
            ErrorKind::RateLimit => format!(
                "{} sin cuota; esperá o sumá otra clave en .env",
                self.provider
            ),
            ErrorKind::Auth => format!("Clave {} rechazada; revisá el .env", self.provider),
            ErrorKind::Network => format!(
                "Sin respuesta de {} (red o timeout); reintentá la pregunta",
                self.provider
            ),
            ErrorKind::Cancelled => "Turno cancelado".to_string(),
            ErrorKind::Permanent => format!("{} no pudo responder este turno", self.provider),
        }
    }
}

impl fmt::Display for ProviderError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{} ({}): {}", self.provider, self.kind.as_str(), self.detail)
    }
}

impl std::error::Error for ProviderError {}

pub fn classify_error(detail: &str) -> ErrorKind {
    let low = detail.to_ascii_lowercase();
    const SATURATION: &[&str] = &[
        "worker local total request limit",
        "resourceexhausted",
        "503",
        "502",
        "504",
        "overloaded",
        "capacity",
    ];
    if SATURATION.iter().any(|m| low.contains(m)) {
        return ErrorKind::Saturation;
    }
    const RATE_LIMIT: &[&str] = &[
        "429",
        "rate limit",
        "rate_limit",
        "quota",
        "too many requests",
    ];
    if RATE_LIMIT.iter().any(|m| low.contains(m)) {
        return ErrorKind::RateLimit;
    }
    const AUTH: &[&str] = &[
        "401",
        "402",
        "403",
        "credit",
        "invalid api key",
        "unauthorized",
    ];
    if AUTH.iter().any(|m| low.contains(m)) {
        return ErrorKind::Auth;
    }
    const NETWORK: &[&str] = &[
        "timed out",
        "timeout",
        "408",
        "connection",
        "conexión",
        "conexion",
        "temporarily unavailable",
        "reset by peer",
        "500",
    ];
    if NETWORK.iter().any(|m| low.contains(m)) {
        return ErrorKind::Network;
    }
    ErrorKind::Permanent
}

pub fn cooldown_for(kind: ErrorKind) -> Duration {
    match kind {
        ErrorKind::Saturation => Duration::from_secs(6),
        ErrorKind::RateLimit => Duration::from_secs(45),
        ErrorKind::Auth => Duration::from_secs(600),
        ErrorKind::Network | ErrorKind::Permanent | ErrorKind::Cancelled => Duration::from_secs(30),
    }
}

pub fn is_socket_blocked_error(detail: &str) -> bool {
    let low = detail.to_ascii_lowercase();
    low.contains("10013") || low.contains("winerror 10013")
}

pub fn request_timeout_for(max_tokens: u32, base_secs: f64, ceiling_secs: f64) -> Duration {
    let extra = (max_tokens.saturating_sub(300) as f64) / 300.0 * 6.0;
    let secs = (base_secs + extra).min(ceiling_secs).max(1.0);
    Duration::from_secs_f64(secs)
}

pub fn token_budget_for_mode(mode: AssistMode) -> u32 {
    if mode.is_long_form() { 700 } else { 270 }
}

#[derive(Clone, Default)]
pub struct CancelToken {
    cancelled: Arc<AtomicBool>,
    notify: Arc<Notify>,
}

impl CancelToken {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn cancel(&self) {
        if !self.cancelled.swap(true, Ordering::SeqCst) {
            self.notify.notify_waiters();
        }
    }

    pub fn is_cancelled(&self) -> bool {
        self.cancelled.load(Ordering::SeqCst)
    }

    pub async fn cancelled(&self) {
        if self.is_cancelled() {
            return;
        }
        let notified = self.notify.notified();
        if self.is_cancelled() {
            return;
        }
        notified.await;
    }
}

#[derive(Clone)]
pub struct StreamRequest {
    pub prompt: String,
    pub system: Option<String>,
    pub max_tokens: u32,
    pub budget: Duration,
    pub cancel: CancelToken,
}

pub type ProviderFuture<'a> =
    Pin<Box<dyn Future<Output = Result<String, ProviderError>> + Send + 'a>>;

pub trait Provider: Send + Sync {
    fn name(&self) -> &str;
    fn model(&self) -> &str;
    fn is_configured(&self) -> bool;
    fn stream_generate<'a>(
        &'a self,
        req: StreamRequest,
        on_chunk: Box<dyn FnMut(&str) + Send + 'a>,
    ) -> ProviderFuture<'a>;
}
