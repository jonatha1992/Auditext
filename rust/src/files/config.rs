//! Descubrimiento del modelo GGML de Whisper y parámetros de ejecución.

use std::collections::HashMap;
use std::env;
use std::path::{Path, PathBuf};

use crate::paths::data_home;

pub const DEFAULT_MODEL_FILE: &str = "ggml-small-q8_0.bin";
const FALLBACK_MODEL_FILE: &str = "ggml-small.bin";
const DEFAULT_THREADS: i32 = 4;

pub fn whisper_threads() -> i32 {
    env::var("AUDITEXT_WHISPER_THREADS")
        .ok()
        .and_then(|v| v.trim().parse::<i32>().ok())
        .filter(|&n| n >= 1)
        .unwrap_or_else(|| physical_cores().unwrap_or(DEFAULT_THREADS).min(8))
}

#[cfg(windows)]
fn physical_cores() -> Option<i32> {
    use windows::Win32::Foundation::ERROR_INSUFFICIENT_BUFFER;
    use windows::Win32::System::SystemInformation::{
        GetLogicalProcessorInformation, RelationProcessorCore, SYSTEM_LOGICAL_PROCESSOR_INFORMATION,
    };

    let mut bytes = 0;
    // SAFETY: la primera consulta pide el tamaño sin escribir en un búfer.
    let error = unsafe { GetLogicalProcessorInformation(None, &mut bytes) }.err()?;
    if error.code() != ERROR_INSUFFICIENT_BUFFER.to_hresult() {
        return None;
    }
    let record_size = size_of::<SYSTEM_LOGICAL_PROCESSOR_INFORMATION>();
    let mut records = vec![
        SYSTEM_LOGICAL_PROCESSOR_INFORMATION::default();
        (bytes as usize).div_ceil(record_size)
    ];
    // SAFETY: el búfer alineado se dimensionó con el tamaño que devolvió la API.
    unsafe { GetLogicalProcessorInformation(Some(records.as_mut_ptr()), &mut bytes) }.ok()?;
    let count = records[..bytes as usize / record_size]
        .iter()
        .filter(|record| record.Relationship == RelationProcessorCore)
        .count() as i32;
    (count > 0).then_some(count)
}

#[cfg(not(windows))]
fn physical_cores() -> Option<i32> {
    None
}

pub fn discover_whisper_model() -> Result<PathBuf, String> {
    let env_map: HashMap<String, String> = env::vars().collect();
    discover_whisper_model_with(data_home(), &env_map)
}

fn discover_whisper_model_with(
    home: Result<&Path, &str>,
    env_map: &HashMap<String, String>,
) -> Result<PathBuf, String> {
    if let Some(override_path) = env_map
        .get("AUDITEXT_WHISPER_MODEL")
        .map(|s| s.trim())
        .filter(|s| !s.is_empty())
    {
        let candidate = PathBuf::from(override_path);
        if candidate.is_file() {
            return Ok(candidate);
        }
        return Err(format!(
            "No se encontró el modelo Whisper configurado en AUDITEXT_WHISPER_MODEL: {}",
            candidate.display()
        ));
    }

    let home = home?;
    let dirs = [home.join("models/whisper"), home.join(".cache/whisper"), home.to_path_buf()];

    for name in [DEFAULT_MODEL_FILE, FALLBACK_MODEL_FILE] {
        for dir in &dirs {
            let candidate = dir.join(name);
            if candidate.is_file() {
                return Ok(candidate);
            }
        }
    }

    Err(format!(
        "Falta modelo Whisper ({DEFAULT_MODEL_FILE}). Ubicalo en .cache/whisper/ o definí AUDITEXT_WHISPER_MODEL."
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn discovers_model_from_repo_cache_and_env_override() {
        let root = env::temp_dir().join(format!("auditext-whisper-cfg-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        let cache_dir = root.join(".cache").join("whisper");
        fs::create_dir_all(&cache_dir).unwrap();
        let model = cache_dir.join(DEFAULT_MODEL_FILE);
        fs::write(&model, b"ggml").unwrap();

        let empty = HashMap::new();
        let found = discover_whisper_model_with(Ok(&root), &empty).unwrap();
        assert_eq!(found, model);

        let exe_dir = root.join("portable");
        let packaged_dir = exe_dir.join("models/whisper");
        fs::create_dir_all(&packaged_dir).unwrap();
        let packaged = packaged_dir.join(DEFAULT_MODEL_FILE);
        fs::write(&packaged, b"ggml").unwrap();
        let found = discover_whisper_model_with(Ok(&exe_dir), &empty).unwrap();
        assert_eq!(found, packaged);

        let custom = root.join("custom.bin");
        fs::write(&custom, b"ggml").unwrap();
        let mut env_map = HashMap::new();
        env_map.insert(
            "AUDITEXT_WHISPER_MODEL".into(),
            custom.to_string_lossy().into_owned(),
        );
        let overridden = discover_whisper_model_with(Err("Falta AUDITEXT_HOME"), &env_map).unwrap();
        assert_eq!(overridden, custom);

        let _ = fs::remove_dir_all(&root);
    }
}
