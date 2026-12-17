//! Subproceso `auditext-audio-v2` y lectura de eventos JSONL de Vosk.

use std::env;
use std::io::{self, BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

use crossbeam_channel::{Receiver, RecvTimeoutError, unbounded};
use serde::Deserialize;

use super::config::SttConfig;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

const DEFAULT_READY_TIMEOUT: Duration = Duration::from_secs(15);

#[derive(Debug, Clone, PartialEq)]
pub enum SttEvent {
    Ready {
        load_ms: f64,
    },
    Partial {
        text: String,
        samples: u64,
        elapsed_ms: f64,
        decode_ms: f64,
    },
    Endpoint {
        text: String,
        samples: u64,
        elapsed_ms: f64,
        decode_ms: f64,
    },
    Closed,
}

#[derive(Debug, Deserialize)]
struct RawSttLine {
    event: String,
    #[serde(default)]
    text: String,
    #[serde(default)]
    samples: u64,
    #[serde(default)]
    elapsed_ms: f64,
    #[serde(default)]
    decode_ms: f64,
    #[serde(default)]
    load_ms: f64,
}

#[derive(Clone)]
pub struct SttKillHandle {
    child: Arc<Mutex<Option<Child>>>,
}

impl SttKillHandle {
    /// Mata y recolecta el subproceso en un hilo aparte para nunca bloquear la UI.
    pub fn kill_detached(&self) {
        let child_slot = Arc::clone(&self.child);
        let _ = thread::Builder::new()
            .name("resolver-stt-kill".into())
            .spawn(move || {
                let child_opt = child_slot.lock().ok().and_then(|mut guard| guard.take());
                if let Some(mut child) = child_opt {
                    let _ = child.kill();
                    let _ = child.wait();
                }
            });
    }
}

pub struct SttProcess {
    stdin: Option<ChildStdin>,
    events_rx: Receiver<SttEvent>,
    kill_handle: SttKillHandle,
}

impl SttProcess {
    pub fn spawn(config: &SttConfig) -> Result<Self, String> {
        Self::spawn_with_timeout(config, DEFAULT_READY_TIMEOUT)
    }

    pub fn spawn_with_timeout(
        config: &SttConfig,
        ready_timeout: Duration,
    ) -> Result<Self, String> {
        let mut cmd = Command::new(&config.binary_path);
        cmd.arg("--stream")
            .arg(&config.model_dir)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());

        if let Some(lib_dir) = &config.lib_dir {
            let mut paths = vec![lib_dir.clone()];
            if let Some(existing) = env::var_os("PATH") {
                paths.extend(env::split_paths(&existing));
            }
            if let Ok(joined) = env::join_paths(paths) {
                cmd.env("PATH", joined);
            }
        }

        #[cfg(windows)]
        {
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        let mut child = cmd
            .spawn()
            .map_err(|e| format!("No se pudo iniciar motor de voz: {e}"))?;
        let stdin = child
            .stdin
            .take()
            .ok_or_else(|| "Motor de voz sin stdin".to_string())?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| "Motor de voz sin stdout".to_string())?;

        let kill_handle = SttKillHandle {
            child: Arc::new(Mutex::new(Some(child))),
        };
        let (tx, rx) = unbounded();

        thread::Builder::new()
            .name("resolver-stt-stdout".into())
            .spawn(move || {
                let reader = BufReader::new(stdout);
                for line in reader.lines() {
                    let Ok(line) = line else {
                        break;
                    };
                    let trimmed = line.trim();
                    if trimmed.is_empty() {
                        continue;
                    }
                    if let Some(event) = parse_stt_line(trimmed)
                        && tx.send(event).is_err()
                    {
                        break;
                    }
                }
                let _ = tx.send(SttEvent::Closed);
            })
            .map_err(|e| format!("No se pudo iniciar lector STT: {e}"))?;

        match rx.recv_timeout(ready_timeout) {
            Ok(SttEvent::Ready { .. }) => Ok(Self {
                stdin: Some(stdin),
                events_rx: rx,
                kill_handle,
            }),
            Ok(SttEvent::Closed) => {
                kill_handle.kill_detached();
                Err("El motor de voz se cerró antes de quedar listo".into())
            }
            Ok(_) => {
                kill_handle.kill_detached();
                Err("Evento inesperado al iniciar el motor de voz".into())
            }
            Err(RecvTimeoutError::Timeout) => {
                kill_handle.kill_detached();
                Err("Timeout esperando al motor de voz".into())
            }
            Err(RecvTimeoutError::Disconnected) => {
                kill_handle.kill_detached();
                Err("Canal del motor de voz desconectado".into())
            }
        }
    }

    pub fn take_stdin(&mut self) -> Option<ChildStdin> {
        self.stdin.take()
    }

    pub fn events_rx(&self) -> &Receiver<SttEvent> {
        &self.events_rx
    }

    pub fn kill_handle(&self) -> SttKillHandle {
        self.kill_handle.clone()
    }

    #[allow(dead_code)]
    pub fn write_pcm(&mut self, bytes: &[u8]) -> io::Result<()> {
        if let Some(stdin) = self.stdin.as_mut() {
            stdin.write_all(bytes)?;
            stdin.flush()?;
        }
        Ok(())
    }

    #[allow(dead_code)]
    pub fn close_stdin(&mut self) {
        self.stdin.take();
    }
}

impl Drop for SttProcess {
    fn drop(&mut self) {
        self.stdin.take();
        self.kill_handle.kill_detached();
    }
}

pub fn parse_stt_line(line: &str) -> Option<SttEvent> {
    let raw: RawSttLine = serde_json::from_str(line).ok()?;
    match raw.event.as_str() {
        "ready" => Some(SttEvent::Ready {
            load_ms: raw.load_ms,
        }),
        "partial" => Some(SttEvent::Partial {
            text: raw.text,
            samples: raw.samples,
            elapsed_ms: raw.elapsed_ms,
            decode_ms: raw.decode_ms,
        }),
        "endpoint" => Some(SttEvent::Endpoint {
            text: raw.text,
            samples: raw.samples,
            elapsed_ms: raw.elapsed_ms,
            decode_ms: raw.decode_ms,
        }),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use std::time::Instant;

    use super::*;
    use crate::stt::config::discover_stt_config_with;
    use std::collections::HashMap;

    #[test]
    fn parses_jsonl_protocol_events() {
        let ready = parse_stt_line(r#"{"event":"ready","load_ms":420.5}"#).unwrap();
        assert!(matches!(ready, SttEvent::Ready { load_ms } if (load_ms - 420.5).abs() < 0.01));

        let partial = parse_stt_line(
            r#"{"event":"partial","text":"hola mundo","samples":8000,"elapsed_ms":500.0,"decode_ms":12.0}"#,
        )
        .unwrap();
        assert!(matches!(partial, SttEvent::Partial { text, samples: 8000, .. } if text == "hola mundo"));

        let endpoint = parse_stt_line(
            r#"{"event":"endpoint","text":"hola mundo","samples":16000,"elapsed_ms":1000.0,"decode_ms":14.0}"#,
        )
        .unwrap();
        assert!(matches!(endpoint, SttEvent::Endpoint { text, samples: 16000, .. } if text == "hola mundo"));
    }

    #[test]
    fn integration_streams_synthetic_pcm_to_real_vosk_binary() {
        let home = crate::paths::data_home().expect("definir AUDITEXT_HOME para probar Vosk");
        let cfg = discover_stt_config_with(Some(home), &HashMap::new())
            .expect("se esperaba el motor de voz y modelo Vosk en AUDITEXT_HOME");
        let mut pcm_bytes = include_bytes!("../../tests/fixtures/stt/control_agua.pcm").to_vec();
        // Dos segundos de silencio al final para forzar endpoint
        pcm_bytes.resize(pcm_bytes.len() + 16_000 * 2 * 2, 0);

        let mut proc = SttProcess::spawn(&cfg).expect("iniciar auditext-audio-v2");
        for chunk in pcm_bytes.chunks(6_400) {
            proc.write_pcm(chunk).expect("escribir PCM");
        }
        proc.close_stdin();

        let mut partials = Vec::new();
        let mut endpoints = Vec::new();
        let deadline = Instant::now() + Duration::from_secs(10);
        while Instant::now() < deadline {
            match proc.events_rx().recv_timeout(Duration::from_millis(500)) {
                Ok(SttEvent::Partial { text, .. }) => partials.push(text),
                Ok(SttEvent::Endpoint { text, .. }) => endpoints.push(text),
                Ok(SttEvent::Closed) => break,
                Ok(SttEvent::Ready { .. }) => {}
                Err(_) => break,
            }
        }

        let joined = endpoints.join(" ").to_lowercase();
        assert!(!partials.is_empty(), "se esperaba al menos un partial");
        assert!(!endpoints.is_empty(), "se esperaba al menos un endpoint");
        assert!(
            joined.contains("agua") || joined.contains("hierve") || joined.contains("grados"),
            "texto inesperado en endpoint: {joined}"
        );
    }
}
