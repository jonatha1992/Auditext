use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::files::TranscriptSegment;

use super::{
    Event, Header, Outcome, Turn, report,
    rules::{DEFAULT_MODEL, Proposal, ollama_client, rules},
};

#[derive(Deserialize)]
struct RuleCase {
    name: String,
    text: String,
    duration: f64,
    keywords: String,
}

#[derive(Serialize)]
struct RuleResult {
    name: String,
    proposal: &'static str,
    reason: &'static str,
    hits: Vec<String>,
}

#[derive(Serialize)]
struct ParityOutput {
    docx_path: String,
    rules: Vec<RuleResult>,
    ollama_check: String,
}

pub fn run_parity(dir: &Path) -> i32 {
    if let Err(err) = fs::create_dir_all(dir) {
        eprintln!("[diligencia-parity] no se pudo crear {}: {err}", dir.display());
        return 1;
    }
    let docx_path = dir.join("rust_informe.docx");
    let header = Header {
        previous: "PREVIO 123".into(),
        elevated: "ELEVADO 456".into(),
        produced: "01".into(),
        subscriber: "1122334455".into(),
        cd: "CD-01".into(),
        date: "17/12/2026".into(),
    };
    let events = vec![
        Event {
            path: PathBuf::from("B-112233-2026-05-01-090000-01.wav"),
            base: ["Entrante".into(), "111".into(), "222".into(), "01/05/2026 09:00:00".into(), "01/05/2026 09:00:10".into()],
            cell: None,
            has_sidecar: true,
            duration: 10.0,
            outcome: Outcome::Negative,
            names: Default::default(),
            transcript: String::new(),
            turns: Vec::new(),
        },
        Event {
            path: PathBuf::from("B-112233-2026-05-01-093000-02.wav"),
            base: ["Saliente".into(), "222".into(), "444".into(), "01/05/2026 09:30:00".into(), "01/05/2026 09:30:18".into()],
            cell: None,
            has_sidecar: true,
            duration: 18.0,
            outcome: Outcome::Irrelevant,
            names: Default::default(),
            transcript: String::new(),
            turns: Vec::new(),
        },
        Event {
            path: PathBuf::from("B-112233-2026-05-01-100000-03.wav"),
            base: ["Saliente".into(), "222".into(), "333".into(), "01/05/2026 10:00:00".into(), "01/05/2026 10:00:40".into()],
            cell: Some(["4G".into(), "Mitre".into(), "100".into(), "CABA".into(), "BA".into(), "-34".into(), "-58".into(), "90".into(), "300".into()]),
            has_sidecar: true,
            duration: 40.0,
            outcome: Outcome::Transcribe,
            names: ["Juan".into(), "Pedro".into()],
            transcript: String::new(),
            turns: vec![
                Turn { segment: TranscriptSegment { start_secs: 0.0, end_secs: 2.0, text: "Hola".into() }, speaker_b: false },
                Turn { segment: TranscriptSegment { start_secs: 2.0, end_secs: 4.0, text: "todo bien".into() }, speaker_b: false },
                Turn { segment: TranscriptSegment { start_secs: 4.0, end_secs: 6.0, text: "Sí, perfecto".into() }, speaker_b: true },
            ],
        },
    ];
    if let Err(err) = report::export(&docx_path, &header, &events) {
        eprintln!("[diligencia-parity] error exportando docx: {err}");
        return 1;
    }

    let cases_path = dir.join("rules_cases.json");
    let mut rule_results = Vec::new();
    if let Ok(raw) = fs::read_to_string(&cases_path) {
        let cases: Vec<RuleCase> = match serde_json::from_str(&raw) {
            Ok(c) => c,
            Err(err) => {
                eprintln!("[diligencia-parity] error leyendo rules_cases.json: {err}");
                return 1;
            }
        };
        for case in cases {
            let sug = rules(&case.text, case.duration, &case.keywords);
            let proposal = match sug.proposal {
                Proposal::Negative => "negative",
                Proposal::Review => "review",
                Proposal::Transcribe => "transcribe",
            };
            rule_results.push(RuleResult {
                name: case.name,
                proposal,
                reason: sug.reason,
                hits: sug.hits,
            });
        }
    }

    let ollama_check = match (ollama_client(), tokio::runtime::Builder::new_current_thread().enable_all().build()) {
        (Ok(client), Ok(rt)) => {
            let mut sug = rules("Hablamos mañana sobre el partido de fútbol", 25.0, "");
            match rt.block_on(sug.with_ollama(&client, "Hablamos mañana sobre el partido de fútbol", 25.0, DEFAULT_MODEL)) {
                Ok(()) => format!("OK: {}", sug.summary),
                Err(err) => format!("{err} Se usaron reglas en los audios sin análisis local."),
            }
        }
        (Err(err), _) => format!("Error cliente: {err}"),
        (_, Err(err)) => format!("Error runtime: {err}"),
    };

    let out = ParityOutput {
        docx_path: docx_path.display().to_string(),
        rules: rule_results,
        ollama_check,
    };
    let out_path = dir.join("rust_parity.json");
    if let Err(err) = fs::write(&out_path, serde_json::to_string_pretty(&out).unwrap_or_default()) {
        eprintln!("[diligencia-parity] error escribiendo salida: {err}");
        return 1;
    }
    0
}
