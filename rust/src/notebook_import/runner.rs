//! Entrada headless para `--import-notebook` y `--list-notebooks`.

use std::path::Path;
use std::sync::atomic::AtomicBool;

use crate::rag::catalog::DEFAULT_PROFILE;

use super::cli::NlmClient;
use super::{ImportRequest, import_notebook};

pub fn run_headless_import(
    notebook_id: &str,
    subject: Option<&str>,
    profile: Option<&str>,
    index_dir: Option<&Path>,
    refresh: bool,
) -> i32 {
    let Some(title) = subject.map(str::trim).filter(|s| !s.is_empty()) else {
        eprintln!("[import] Falta --subject <nombre>");
        return 2;
    };
    let profile = profile.filter(|s| !s.is_empty()).unwrap_or(DEFAULT_PROFILE);
    let client = match NlmClient::discover() {
        Ok(c) => c,
        Err(err) => {
            eprintln!("[import] {err}");
            return 1;
        }
    };
    let cancel = AtomicBool::new(false);
    let mut on_progress = |p: super::ImportProgress| {
        if p.total > 0 {
            eprintln!("[import] [{}/{}] {}", p.current, p.total, p.stage);
        } else {
            eprintln!("[import] {}", p.stage);
        }
    };
    let req = ImportRequest {
        profile,
        notebook_id,
        title,
        refresh,
        root: index_dir,
    };
    match import_notebook(&client, &req, &cancel, &mut on_progress) {
        Ok(result) => {
            if let Ok(json) = serde_json::to_string(&result) {
                println!("IMPORT_RESULT={json}");
            }
            0
        }
        Err(err) => {
            eprintln!("[import] {err}");
            1
        }
    }
}

pub fn run_headless_list(profile: Option<&str>) -> i32 {
    let client = match NlmClient::discover() {
        Ok(c) => c,
        Err(err) => {
            eprintln!("[import] {err}");
            return 1;
        }
    };
    let cancel = AtomicBool::new(false);
    match client.list_notebooks(profile, &cancel) {
        Ok(notebooks) => {
            if let Ok(json) = serde_json::to_string(&notebooks) {
                println!("NOTEBOOKS_JSON={json}");
            }
            0
        }
        Err(err) => {
            eprintln!("[import] {err}");
            1
        }
    }
}
