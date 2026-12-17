//! Configuración de proveedores OpenAI-compatibles (DeepSeek, Groq, NVIDIA).

use std::collections::HashMap;

use serde_json::{Value, json};

use super::prompt::{DEFAULT_SYSTEM_DEEPSEEK, DEFAULT_SYSTEM_GROQ, DEFAULT_SYSTEM_NVIDIA};

const GROQ_MIN_REASONING_TOKENS: u32 = 700;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProviderFlavor {
    DeepSeek,
    Groq,
    Nvidia,
}

#[derive(Debug, Clone)]
pub struct OpenAiProviderConfig {
    pub name: String,
    pub flavor: ProviderFlavor,
    pub base_url: String,
    pub model: String,
    pub default_system: String,
    pub base_timeout_secs: f64,
    pub max_timeout_secs: f64,
    pub total_budget_secs: f64,
    pub user_agent: Option<String>,
}

impl OpenAiProviderConfig {
    pub fn deepseek(dotenv: Option<&HashMap<String, String>>) -> Self {
        Self {
            name: "DeepSeek".to_string(),
            flavor: ProviderFlavor::DeepSeek,
            base_url: env_or("DEEPSEEK_BASE_URL", "https://api.deepseek.com", dotenv)
                .trim_end_matches('/')
                .to_string(),
            model: env_or("DEEPSEEK_MODEL", "deepseek-flash", dotenv),
            default_system: DEFAULT_SYSTEM_DEEPSEEK.to_string(),
            base_timeout_secs: 20.0,
            max_timeout_secs: 45.0,
            total_budget_secs: env_f64("DEEPSEEK_TOTAL_BUDGET_SECONDS", 25.0, dotenv),
            user_agent: None,
        }
    }

    pub fn groq(dotenv: Option<&HashMap<String, String>>) -> Self {
        Self {
            name: "Groq".to_string(),
            flavor: ProviderFlavor::Groq,
            base_url: env_or("GROQ_BASE_URL", "https://api.groq.com/openai/v1", dotenv)
                .trim_end_matches('/')
                .to_string(),
            model: env_or("GROQ_MODEL", "openai/gpt-oss-120b", dotenv),
            default_system: DEFAULT_SYSTEM_GROQ.to_string(),
            base_timeout_secs: 20.0,
            max_timeout_secs: 40.0,
            total_budget_secs: env_f64("GROQ_TOTAL_BUDGET_SECONDS", 40.0, dotenv),
            user_agent: Some(env_or("GROQ_USER_AGENT", "AudioText/1.0 (desktop)", dotenv)),
        }
    }

    pub fn nvidia(dotenv: Option<&HashMap<String, String>>) -> Self {
        Self {
            name: "NVIDIA".to_string(),
            flavor: ProviderFlavor::Nvidia,
            base_url: env_or(
                "NVIDIA_BASE_URL",
                "https://integrate.api.nvidia.com/v1",
                dotenv,
            )
            .trim_end_matches('/')
            .to_string(),
            model: env_or(
                "NVIDIA_MODEL",
                "nvidia/nemotron-3.5-lightning-30b-a3b",
                dotenv,
            ),
            default_system: DEFAULT_SYSTEM_NVIDIA.to_string(),
            base_timeout_secs: 20.0,
            max_timeout_secs: 40.0,
            total_budget_secs: env_f64("NVIDIA_TOTAL_BUDGET_SECONDS", 45.0, dotenv),
            user_agent: None,
        }
    }

    pub fn effective_max_tokens(&self, requested: u32) -> u32 {
        if self.flavor == ProviderFlavor::Groq
            && self.model.to_ascii_lowercase().contains("gpt-oss")
        {
            requested.max(GROQ_MIN_REASONING_TOKENS)
        } else {
            requested
        }
    }

    pub fn build_body(&self, prompt: &str, system: Option<&str>, max_tokens: u32) -> Value {
        let sys = system.unwrap_or(&self.default_system);
        let eff_tokens = self.effective_max_tokens(max_tokens);
        let mut body = json!({
            "model": self.model,
            "messages": [
                { "role": "system", "content": sys },
                { "role": "user", "content": prompt }
            ],
            "temperature": 0.2,
            "max_tokens": eff_tokens,
            "stream": true
        });
        if let Some(obj) = body.as_object_mut() {
            match self.flavor {
                ProviderFlavor::DeepSeek => {
                    obj.insert("thinking".to_string(), json!({ "type": "disabled" }));
                }
                ProviderFlavor::Groq => {
                    if self.model.to_ascii_lowercase().contains("gpt-oss") {
                        obj.insert("reasoning_effort".to_string(), json!("low"));
                    }
                }
                ProviderFlavor::Nvidia => {
                    obj.insert("reasoning_budget".to_string(), json!(0));
                }
            }
        }
        body
    }
}

fn env_or(name: &str, default: &str, dotenv: Option<&HashMap<String, String>>) -> String {
    std::env::var(name)
        .ok()
        .map(|v| v.trim().to_string())
        .filter(|v| !v.is_empty())
        .or_else(|| {
            dotenv
                .and_then(|m| m.get(name))
                .map(|v| v.trim().to_string())
                .filter(|v| !v.is_empty())
        })
        .unwrap_or_else(|| default.to_string())
}

fn env_f64(name: &str, default: f64, dotenv: Option<&HashMap<String, String>>) -> f64 {
    env_or(name, "", dotenv)
        .parse::<f64>()
        .ok()
        .filter(|v| *v > 0.0)
        .unwrap_or(default)
}
