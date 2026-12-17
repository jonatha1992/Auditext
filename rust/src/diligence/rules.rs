use std::time::Duration;

use serde::Deserialize;
use serde_json::json;
use unicode_normalization::{UnicodeNormalization, char::is_combining_mark};

use super::Outcome;

const BUILTIN: [&str; 8] = ["porro", "merca", "plata", "fierro", "paquete", "transa", "cana", "gendarmería"];
const AUTOMATED: [&str; 7] = ["el numero que usted marco", "deje su mensaje", "despues del tono", "comuniquese mas tarde", "no se encuentra disponible", "fuera del area", "buzon de voz"];
const FILLER: &str = "hola adios chau alo si no bueno eh ah che dale buenas buen dia tardes noches que tal hello uno dos tres cuatro cinco seis siete ocho nueve cero diez";

pub const DEFAULT_MODEL: &str = "qwen2.5:7b-instruct";
const ENDPOINT: &str = "http://127.0.0.1:11434/api/generate";

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Proposal {
    Negative,
    Review,
    Transcribe,
}

impl Proposal {
    pub fn label(self) -> &'static str {
        match self {
            Self::Negative => "Negativo",
            Self::Review => "Revisar",
            Self::Transcribe => "Transcribir",
        }
    }

    pub fn outcome(self) -> Outcome {
        match self {
            Self::Negative => Outcome::Negative,
            Self::Review | Self::Transcribe => Outcome::Transcribe,
        }
    }
}

#[derive(Debug)]
pub struct Suggestion {
    pub proposal: Proposal,
    pub reason: &'static str,
    pub hits: Vec<String>,
    pub summary: String,
}

fn normalize(text: &str) -> String {
    text.chars().flat_map(char::to_lowercase).nfd().filter(|&ch| !is_combining_mark(ch)).collect::<String>().replace('ß', "ss")
}

pub fn rules(text: &str, duration: f64, keywords: &str) -> Suggestion {
    let plain = normalize(text);
    let words: Vec<_> = plain.split(|ch: char| !ch.is_ascii_alphanumeric()).filter(|s| !s.is_empty()).collect();
    let normalized = words.join(" ");
    let hits: Vec<_> = keywords.split([',', ';', '\n']).map(str::trim).filter(|s| !s.is_empty()).chain(BUILTIN).filter(|term| {
        let needle = normalize(term);
        let needle = needle.trim();
        !needle.is_empty() && normalized.match_indices(needle).any(|(start, _)| {
            let bytes = normalized.as_bytes();
            (start == 0 || !bytes[start - 1].is_ascii_alphanumeric()) &&
                (start + needle.len() == bytes.len() || !bytes[start + needle.len()].is_ascii_alphanumeric())
        })
    }).map(str::to_owned).collect();
    let (proposal, reason) = if !hits.is_empty() {
        (Proposal::Review, "Se detectaron palabras clave configuradas.")
    } else if words.len() < 3 || !plain.chars().any(char::is_alphabetic) {
        (Proposal::Negative, "No hay suficiente diálogo para transcribir.")
    } else if AUTOMATED.iter().any(|phrase| normalized.contains(phrase)) {
        (Proposal::Negative, "Mensaje automático o buzón de voz.")
    } else if words.iter().all(|word| word.bytes().all(|b| b.is_ascii_digit()) || FILLER.split_whitespace().any(|item| item == *word)) {
        (Proposal::Negative, "Sólo saludos, despedidas o números: no hay conversación.")
    } else {
        (if duration > 60.0 { Proposal::Review } else { Proposal::Transcribe }, "Sin regla concluyente; revisá la transcripción.")
    };
    Suggestion { proposal, reason, hits, summary: String::new() }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Analysis {
    summary: String,
    #[serde(rename = "personas")]
    _people: Vec<String>,
    #[serde(rename = "lugares")]
    _places: Vec<String>,
    #[serde(rename = "horarios")]
    _times: Vec<String>,
    propuesta: Proposal,
}

impl Suggestion {
    pub async fn with_ollama(&mut self, client: &reqwest::Client, text: &str, duration: f64, model: &str) -> Result<(), String> {
        self.with_ollama_endpoint(client, ENDPOINT, text, duration, model).await
    }

    pub(crate) async fn with_ollama_endpoint(&mut self, client: &reqwest::Client, endpoint: &str, text: &str, duration: f64, model: &str) -> Result<(), String> {
        #[derive(Deserialize)]
        struct Envelope { response: String }
        let prompt = format!("Analizá esta transcripción y devolvé sólo JSON con exactamente summary (1-2 líneas), personas (array), lugares (array), horarios (array), propuesta (negative|review|transcribe). No inventes.\n{text}");
        let response = client.post(endpoint).json(&json!({
            "model": model, "prompt": prompt, "stream": false, "format": "json", "options": {"temperature": 0}
        })).send().await.and_then(reqwest::Response::error_for_status).map_err(|err| {
            if err.is_connect() { "Ollama no está en ejecución o no responde en el puerto 11434.".to_owned() }
            else if err.is_timeout() { "Ollama no respondió en 2 segundos.".to_owned() }
            else if err.status() == Some(reqwest::StatusCode::NOT_FOUND) { format!("Ollama no encontró el modelo {model}.") }
            else { format!("Ollama no pudo analizar la transcripción: {err}") }
        })?;
        let envelope = response.json::<Envelope>().await.map_err(|_| "Ollama no devolvió una respuesta válida a tiempo.".to_owned())?;
        let analysis: Analysis = serde_json::from_str(&envelope.response).map_err(|_| "Ollama devolvió un análisis inválido.".to_owned())?;
        self.proposal = if (!self.hits.is_empty() || duration > 60.0) && analysis.propuesta == Proposal::Negative {
            Proposal::Review
        } else {
            analysis.propuesta
        };
        if self.hits.is_empty() {
            self.reason = "Propuesta de Ollama.";
        }
        self.summary = analysis.summary.trim().to_owned();
        Ok(())
    }
}

pub fn ollama_client() -> Result<reqwest::Client, reqwest::Error> {
    reqwest::Client::builder().no_proxy().redirect(reqwest::redirect::Policy::none()).timeout(Duration::from_secs(2)).build()
}
