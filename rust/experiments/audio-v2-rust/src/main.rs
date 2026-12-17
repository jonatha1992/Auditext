mod pcm;

use std::env;
use std::error::Error;
use std::ffi::{OsStr, OsString};
use std::io::{self, Write};
use std::path::Path;
use std::process::ExitCode;
use std::thread;
use std::time::Instant;

use serde_json::{Value, json};
use vosk::{DecodingState, LogLevel, Model, Recognizer, set_log_level};

#[derive(Debug, PartialEq, Eq)]
enum Mode<'a> {
    Replay {
        model_path: &'a OsStr,
        pcm_path: &'a OsStr,
    },
    Stream {
        model_path: &'a OsStr,
    },
}

fn parse_mode(args: &[OsString]) -> Result<Mode<'_>, &'static str> {
    match args {
        [flag, model_path] if flag == "--stream" => Ok(Mode::Stream {
            model_path: model_path.as_os_str(),
        }),
        [model_path, pcm_path] if model_path != "--stream" => Ok(Mode::Replay {
            model_path: model_path.as_os_str(),
            pcm_path: pcm_path.as_os_str(),
        }),
        _ => Err("uso: auditext-audio-v2 [--stream] <modelo-vosk> [audio.pcm-s16le-mono-16000]"),
    }
}

fn emit(out: &mut impl Write, event: Value) -> io::Result<()> {
    writeln!(out, "{event}")?;
    out.flush()
}

fn emit_or_closed(out: &mut impl Write, event: Value) -> io::Result<bool> {
    match emit(out, event) {
        Ok(()) => Ok(true),
        Err(err) if err.kind() == io::ErrorKind::BrokenPipe => Ok(false),
        Err(err) => Err(err),
    }
}

fn model_path_str(model_path: &OsStr) -> Result<&str, Box<dyn Error>> {
    model_path
        .to_str()
        .ok_or_else(|| "ruta del modelo no representable en UTF-8".into())
}

fn run_replay(model_path: &OsStr, pcm_path: &OsStr) -> Result<ExitCode, Box<dyn Error>> {
    let mut replay = pcm::Replay::open(Path::new(pcm_path))?;
    let model_path = model_path_str(model_path)?;
    set_log_level(LogLevel::Error);
    let mut out = io::stdout().lock();
    let load_start = Instant::now();
    let model = Model::new(model_path).ok_or("no se pudo cargar el modelo Vosk")?;
    let mut recognizer = Recognizer::new(&model, pcm::RATE as f32)
        .ok_or("no se pudo iniciar el reconocedor Vosk")?;
    emit(
        &mut out,
        json!({"event": "ready", "load_ms": load_start.elapsed().as_secs_f64() * 1000.0}),
    )?;

    let origin = Instant::now();
    let mut samples = 0;
    loop {
        let block = replay.next_block()?;
        if block.is_empty() {
            emit(
                &mut out,
                json!({"event": "no_endpoint", "samples": samples}),
            )?;
            return Ok(ExitCode::from(2));
        }
        samples += block.len() as u64;
        let due = origin + pcm::captured_at(samples);
        thread::sleep(due.saturating_duration_since(Instant::now()));
        let begun = Instant::now();
        let (event, text) = match recognizer.accept_waveform(block)? {
            DecodingState::Finalized => (
                "endpoint",
                recognizer
                    .result()
                    .single()
                    .ok_or("resultado Vosk no esperado")?
                    .text,
            ),
            DecodingState::Running => ("partial", recognizer.partial_result().partial),
            DecodingState::Failed => return Err("Vosk no pudo decodificar el bloque PCM".into()),
        };
        let seen = Instant::now();
        emit(
            &mut out,
            json!({
                "event": event, "text": text, "samples": samples,
                "elapsed_ms": (seen - origin).as_secs_f64() * 1000.0,
                "decode_ms": (seen - begun).as_secs_f64() * 1000.0,
                "send_lag_ms": (begun - due).as_secs_f64() * 1000.0,
            }),
        )?;
        if event == "endpoint" && !text.trim().is_empty() {
            return Ok(ExitCode::SUCCESS);
        }
    }
}

fn run_stream(model_path: &OsStr) -> Result<ExitCode, Box<dyn Error>> {
    let model_path = model_path_str(model_path)?;
    set_log_level(LogLevel::Error);
    let mut out = io::stdout().lock();
    let load_start = Instant::now();
    let model = Model::new(model_path).ok_or("no se pudo cargar el modelo Vosk")?;
    let mut recognizer = Recognizer::new(&model, pcm::RATE as f32)
        .ok_or("no se pudo iniciar el reconocedor Vosk")?;
    if !emit_or_closed(
        &mut out,
        json!({"event": "ready", "load_ms": load_start.elapsed().as_secs_f64() * 1000.0}),
    )? {
        return Ok(ExitCode::SUCCESS);
    }

    let mut stream = pcm::StreamReader::new(io::stdin().lock());
    let origin = Instant::now();
    let mut samples: u64 = 0;
    let mut last_partial = String::new();
    loop {
        let block = stream.next_block()?;
        if block.is_empty() {
            let trailing = recognizer
                .final_result()
                .single()
                .map(|result| result.text)
                .unwrap_or("");
            if !trailing.trim().is_empty() {
                let _ = emit_or_closed(
                    &mut out,
                    json!({
                        "event": "endpoint",
                        "text": trailing,
                        "samples": samples,
                        "elapsed_ms": origin.elapsed().as_secs_f64() * 1000.0,
                        "decode_ms": 0.0,
                    }),
                )?;
            }
            return Ok(ExitCode::SUCCESS);
        }
        samples += block.len() as u64;
        let begun = Instant::now();
        let state = recognizer.accept_waveform(block)?;
        let seen = Instant::now();
        let elapsed_ms = (seen - origin).as_secs_f64() * 1000.0;
        let decode_ms = (seen - begun).as_secs_f64() * 1000.0;
        match state {
            DecodingState::Finalized => {
                let text = recognizer
                    .result()
                    .single()
                    .ok_or("resultado Vosk no esperado")?
                    .text;
                last_partial.clear();
                if !text.trim().is_empty()
                    && !emit_or_closed(
                        &mut out,
                        json!({
                            "event": "endpoint",
                            "text": text,
                            "samples": samples,
                            "elapsed_ms": elapsed_ms,
                            "decode_ms": decode_ms,
                        }),
                    )?
                {
                    return Ok(ExitCode::SUCCESS);
                }
            }
            DecodingState::Running => {
                let text = recognizer.partial_result().partial;
                if !text.trim().is_empty() && text != last_partial {
                    last_partial.clear();
                    last_partial.push_str(text);
                    if !emit_or_closed(
                        &mut out,
                        json!({
                            "event": "partial",
                            "text": text,
                            "samples": samples,
                            "elapsed_ms": elapsed_ms,
                            "decode_ms": decode_ms,
                        }),
                    )? {
                        return Ok(ExitCode::SUCCESS);
                    }
                }
            }
            DecodingState::Failed => return Err("Vosk no pudo decodificar el bloque PCM".into()),
        }
    }
}

fn run() -> Result<ExitCode, Box<dyn Error>> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    match parse_mode(&args)? {
        Mode::Stream { model_path } => run_stream(model_path),
        Mode::Replay {
            model_path,
            pcm_path,
        } => run_replay(model_path, pcm_path),
    }
}

fn main() -> ExitCode {
    match run() {
        Ok(code) => code,
        Err(error) => {
            eprintln!("{error}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_stream_mode() {
        let args = [OsString::from("--stream"), OsString::from("modelo")];
        assert_eq!(
            parse_mode(&args).unwrap(),
            Mode::Stream {
                model_path: OsStr::new("modelo")
            }
        );
    }

    #[test]
    fn parses_replay_mode() {
        let args = [OsString::from("modelo"), OsString::from("audio.pcm")];
        assert_eq!(
            parse_mode(&args).unwrap(),
            Mode::Replay {
                model_path: OsStr::new("modelo"),
                pcm_path: OsStr::new("audio.pcm"),
            }
        );
    }

    #[test]
    fn rejects_invalid_arguments() {
        let empty: [OsString; 0] = [];
        assert!(parse_mode(&empty).is_err());
        let one = [OsString::from("--stream")];
        assert!(parse_mode(&one).is_err());
    }
}
