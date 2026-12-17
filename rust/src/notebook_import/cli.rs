//! Adaptador de proceso hijo para el CLI externo `nlm` (notebooklm-mcp-cli).

use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::OnceLock;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;
use std::time::{Duration, Instant};

use regex::Regex;
use serde_json::Value;

use crate::rag::catalog::is_canonical_uuid;

use super::{ImportError, NotebookRef, ProfileRef, SourceError};

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

const LIST_PROFILES_TIMEOUT: Duration = Duration::from_secs(30);
const LIST_NOTEBOOKS_TIMEOUT: Duration = Duration::from_secs(45);
const SOURCE_TIMEOUT: Duration = Duration::from_secs(35);
const POLL_INTERVAL: Duration = Duration::from_millis(25);

#[derive(Debug, Clone)]
pub struct NlmClient {
    executable: PathBuf,
}

impl NlmClient {
    pub fn new(executable: PathBuf) -> Self {
        Self { executable }
    }

    pub fn discover() -> Result<Self, ImportError> {
        find_nlm_executable().map(Self::new)
    }

    pub fn list_profiles(&self, cancel: &AtomicBool) -> Result<Vec<ProfileRef>, ImportError> {
        let out = run_cli(
            &self.executable,
            &["login", "profile", "list"],
            None,
            LIST_PROFILES_TIMEOUT,
            cancel,
        )?;
        if out.exit_code != 0 {
            let detail = sanitized_cli_error(&out.stderr, &out.stdout);
            return Err(ImportError::Cli(if detail.is_empty() {
                "No se pudieron leer las cuentas de NotebookLM.".into()
            } else {
                detail
            }));
        }
        Ok(parse_profiles_output(&out.stdout))
    }

    pub fn list_notebooks(
        &self,
        profile: Option<&str>,
        cancel: &AtomicBool,
    ) -> Result<Vec<NotebookRef>, ImportError> {
        let mut args: Vec<&str> = vec!["notebook", "list", "--json"];
        if let Some(p) = profile.filter(|s| !s.is_empty()) {
            args.push("--profile");
            args.push(p);
        }
        let out = run_cli(
            &self.executable,
            &args,
            profile,
            LIST_NOTEBOOKS_TIMEOUT,
            cancel,
        )?;
        if out.exit_code != 0 {
            let lower = format!("{} {}", out.stderr, out.stdout).to_lowercase();
            if lower.contains("auth") || lower.contains("login") {
                return Err(ImportError::Cli(
                    "NotebookLM no está conectado. Iniciá sesión con `nlm login`.".into(),
                ));
            }
            let detail = sanitized_cli_error(&out.stderr, &out.stdout);
            return Err(ImportError::Cli(if detail.is_empty() {
                "NotebookLM no pudo completar la operación.".into()
            } else {
                detail
            }));
        }
        let payload: Value = serde_json::from_str(out.stdout.trim()).map_err(|_| {
            ImportError::Cli("NotebookLM devolvió una respuesta inválida.".into())
        })?;
        Ok(parse_notebooks_json(&payload))
    }

    pub fn fetch_source_json(
        &self,
        action: &str,
        identifier: &str,
        notebook: &str,
        profile: &str,
        cancel: &AtomicBool,
    ) -> Result<Value, SourceError> {
        if !matches!(action, "list" | "content") || !is_canonical_uuid(identifier) {
            return Err(SourceError::new(
                "Operación o ID de NotebookLM inválido",
                false,
            ));
        }
        if action == "list" && identifier != notebook {
            return Err(SourceError::new("Cuaderno fuera del piloto", false));
        }
        let args = ["source", action, identifier, "--json", "--profile", profile];
        let out = match run_cli(&self.executable, &args, Some(profile), SOURCE_TIMEOUT, cancel) {
            Ok(out) => out,
            Err(ImportError::Cancelled) => {
                return Err(SourceError::new("cancelado", false));
            }
            Err(ImportError::Cli(msg)) if msg.contains("timeout") => {
                return Err(SourceError::new("timeout 35 s", true));
            }
            Err(err) => {
                return Err(SourceError::new(err.to_string(), false));
            }
        };
        if out.exit_code != 0 {
            let diagnostic = if out.stderr.is_empty() {
                out.stdout.to_lowercase()
            } else {
                out.stderr.to_lowercase()
            };
            let transient = transient_re().find(&diagnostic).map(|m| m.as_str());
            let auth = auth_re().find(&diagnostic).map(|m| m.as_str());
            let reason = auth
                .or(transient)
                .unwrap_or("CLI error");
            return Err(SourceError::new(
                format!("exit {}: {reason}", out.exit_code),
                transient.is_some() && auth.is_none(),
            ));
        }
        serde_json::from_str(&out.stdout)
            .map_err(|_| SourceError::new("JSON inválido", false))
    }
}

struct CliOutput {
    exit_code: i32,
    stdout: String,
    stderr: String,
}

fn run_cli(
    executable: &Path,
    args: &[&str],
    profile: Option<&str>,
    timeout: Duration,
    cancel: &AtomicBool,
) -> Result<CliOutput, ImportError> {
    if cancel.load(Ordering::Relaxed) {
        return Err(ImportError::Cancelled);
    }
    let mut cmd = Command::new(executable);
    cmd.args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .env("PYTHONUTF8", "1");
    if let Some(p) = profile.filter(|s| !s.is_empty()) {
        cmd.env("NLM_PROFILE", p);
    }
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = cmd.spawn().map_err(|err| {
        ImportError::Cli(format!("No se pudo iniciar el cliente NotebookLM: {err}"))
    })?;
    let stdout_handle = read_pipe_async(child.stdout.take());
    let stderr_handle = read_pipe_async(child.stderr.take());

    let start = Instant::now();
    let status = loop {
        if cancel.load(Ordering::Relaxed) {
            let _ = child.kill();
            let _ = child.wait();
            let _ = stdout_handle.join();
            let _ = stderr_handle.join();
            return Err(ImportError::Cancelled);
        }
        match child.try_wait() {
            Ok(Some(status)) => break status,
            Ok(None) => {
                if start.elapsed() >= timeout {
                    let _ = child.kill();
                    let _ = child.wait();
                    let _ = stdout_handle.join();
                    let _ = stderr_handle.join();
                    return Err(ImportError::Cli(format!(
                        "timeout {} s",
                        timeout.as_secs()
                    )));
                }
                thread::sleep(POLL_INTERVAL);
            }
            Err(err) => {
                let _ = child.kill();
                let _ = child.wait();
                let _ = stdout_handle.join();
                let _ = stderr_handle.join();
                return Err(ImportError::Cli(format!("Error esperando a nlm: {err}")));
            }
        }
    };

    Ok(CliOutput {
        exit_code: status.code().unwrap_or(-1),
        stdout: stdout_handle.join().unwrap_or_default(),
        stderr: stderr_handle.join().unwrap_or_default(),
    })
}

fn read_pipe_async<R: Read + Send + 'static>(pipe: Option<R>) -> thread::JoinHandle<String> {
    thread::spawn(move || {
        let mut buf = Vec::new();
        if let Some(mut r) = pipe {
            let _ = r.read_to_end(&mut buf);
        }
        String::from_utf8_lossy(&buf).into_owned()
    })
}

pub fn find_nlm_executable() -> Result<PathBuf, ImportError> {
    if let Ok(explicit) = std::env::var("AUDITEXT_NLM_BIN") {
        let path = PathBuf::from(explicit.trim());
        if path.is_file() {
            return Ok(path);
        }
    }
    let bin_name = if cfg!(target_os = "windows") {
        "nlm.exe"
    } else {
        "nlm"
    };
    let venv_rel = if cfg!(target_os = "windows") {
        Path::new(".venv").join("Scripts").join(bin_name)
    } else {
        Path::new(".venv").join("bin").join(bin_name)
    };
    let home = crate::paths::data_home();
    if let Ok(root) = home {
        for candidate in [root.join(bin_name), root.join(venv_rel)] {
            if candidate.is_file() {
                return Ok(candidate);
            }
        }
    }
    if let Ok(path_var) = std::env::var("PATH") {
        for dir in std::env::split_paths(&path_var) {
            let candidate = dir.join(bin_name);
            if candidate.is_file() {
                return Ok(candidate);
            }
        }
    }
    Err(ImportError::Cli(home.err().unwrap_or(
        "Falta el cliente NotebookLM. Instalá notebooklm-mcp-cli en el entorno.",
    ).into()))
}

pub fn parse_profiles_output(stdout: &str) -> Vec<ProfileRef> {
    let mut profiles = Vec::new();
    for line in stdout.lines() {
        let trimmed_end = line.trim_end();
        if let Some(caps) = profile_line_re().captures(trimmed_end) {
            let name = caps[1].to_string();
            let email = caps[2].trim().to_string();
            if email.is_empty() || email.starts_with('(') {
                continue;
            }
            profiles.push(ProfileRef { name, email });
        }
    }
    profiles
}

pub fn parse_notebooks_json(payload: &Value) -> Vec<NotebookRef> {
    let mut notebooks = Vec::new();
    for item in extract_items(payload) {
        let Some(obj) = item.as_object() else {
            continue;
        };
        let id = obj
            .get("id")
            .or_else(|| obj.get("notebook_id"))
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
            .to_string();
        let title = obj
            .get("title")
            .or_else(|| obj.get("name"))
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
            .to_string();
        if id.is_empty() || title.is_empty() {
            continue;
        }
        let source_count = obj
            .get("source_count")
            .or_else(|| obj.get("sources_count"))
            .and_then(|v| {
                v.as_u64()
                    .or_else(|| v.as_str().and_then(|s| s.parse::<u64>().ok()))
            })
            .unwrap_or(0) as usize;
        notebooks.push(NotebookRef {
            id,
            title,
            source_count,
        });
    }
    notebooks.sort_by_key(|nb| nb.title.to_lowercase());
    notebooks
}

fn extract_items(payload: &Value) -> Vec<&Value> {
    if let Some(arr) = payload.as_array() {
        return arr.iter().filter(|v| v.is_object()).collect();
    }
    let Some(obj) = payload.as_object() else {
        return Vec::new();
    };
    for key in ["notebooks", "items", "data", "results"] {
        if let Some(val) = obj.get(key) {
            if let Some(arr) = val.as_array() {
                return arr.iter().filter(|v| v.is_object()).collect();
            }
            if val.is_object() {
                let nested = extract_items(val);
                if !nested.is_empty() {
                    return nested;
                }
            }
        }
    }
    Vec::new()
}

fn sanitized_cli_error(stderr: &str, stdout: &str) -> String {
    let raw = if stderr.trim().is_empty() {
        stdout.trim()
    } else {
        stderr.trim()
    };
    let first_line = raw.lines().find(|l| !l.trim().is_empty()).unwrap_or("");
    let lower = first_line.to_lowercase();
    if lower.contains("cookie") || lower.contains("token") || lower.contains("authorization") {
        return "Error de autenticación en NotebookLM.".into();
    }
    first_line.chars().take(180).collect()
}

fn profile_line_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^\s{2}(\S+):\s*(.*)$").expect("valid regex"))
}

fn transient_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"\b(?:429|500|502|503|504|timeout|timed out|rate limit)\b").expect("valid regex"))
}

fn auth_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"\b(?:401|403|auth|login|unauthenticated)\b").expect("valid regex"))
}
