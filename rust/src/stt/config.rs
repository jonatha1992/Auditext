//! Descubrimiento de binario STT (`auditext-audio-v2`) y modelo Vosk.

use std::collections::HashMap;
use std::env;
use std::fmt;
use std::path::{Path, PathBuf};

const BINARY_NAME: &str = if cfg!(windows) {
    "auditext-audio-v2.exe"
} else {
    "auditext-audio-v2"
};

const LIB_NAME: &str = if cfg!(windows) {
    "libvosk.dll"
} else if cfg!(target_os = "macos") {
    "libvosk.dylib"
} else {
    "libvosk.so"
};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SttConfig {
    pub binary_path: PathBuf,
    pub model_dir: PathBuf,
    pub lib_dir: Option<PathBuf>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SttDiscoveryError {
    MissingBinary,
    MissingModel,
}

impl SttDiscoveryError {
    pub fn status_message(&self) -> &'static str {
        match self {
            Self::MissingBinary => "Falta motor de voz (auditext-audio-v2)",
            Self::MissingModel => "Falta modelo de voz Vosk (es)",
        }
    }
}

impl fmt::Display for SttDiscoveryError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.status_message())
    }
}

impl std::error::Error for SttDiscoveryError {}

pub fn discover_stt_config() -> Result<SttConfig, SttDiscoveryError> {
    let env_map: HashMap<String, String> = env::vars().collect();
    discover_stt_config_with(crate::paths::data_home().ok(), &env_map)
}

pub fn discover_stt_config_with(
    home: Option<&Path>,
    env_map: &HashMap<String, String>,
) -> Result<SttConfig, SttDiscoveryError> {
    let binary_path = find_binary(home, env_map).ok_or(SttDiscoveryError::MissingBinary)?;
    let model_dir = find_model_dir(home, env_map).ok_or(SttDiscoveryError::MissingModel)?;
    let lib_dir = find_lib_dir(&binary_path, home, env_map);
    Ok(SttConfig { binary_path, model_dir, lib_dir })
}

fn is_valid_vosk_model(path: &Path) -> bool {
    path.is_dir()
        && (path.join("conf").join("model.conf").is_file()
            || path.join("am").join("final.mdl").is_file())
}

fn env_non_empty<'a>(env_map: &'a HashMap<String, String>, key: &str) -> Option<&'a str> {
    env_map.get(key).map(|s| s.trim()).filter(|s| !s.is_empty())
}

fn find_binary(
    home: Option<&Path>,
    env_map: &HashMap<String, String>,
) -> Option<PathBuf> {
    if let Some(override_path) = env_non_empty(env_map, "AUDITEXT_RUST_VOICE_BIN") {
        let candidate = PathBuf::from(override_path);
        return candidate.is_file().then_some(candidate);
    }

    let mut candidates = Vec::new();
    if let Some(root) = home {
        candidates.push(root.join("vosk/bin").join(BINARY_NAME));
        candidates.push(root.join(BINARY_NAME));
        candidates.push(
            root.join("rust/experiments/audio-v2-rust")
                .join("target")
                .join("release")
                .join(BINARY_NAME),
        );
        candidates.push(
            root.join("rust/experiments/audio-v2-rust")
                .join("target")
                .join("debug")
                .join(BINARY_NAME),
        );
        candidates.push(root.join(".cache").join("vosk").join(BINARY_NAME));
    }

    if let Some(found) = candidates.into_iter().find(|p| p.is_file()) {
        return Some(found);
    }

    if let Some(path_var) = env_map.get("PATH") {
        for dir in env::split_paths(path_var) {
            let candidate = dir.join(BINARY_NAME);
            if candidate.is_file() {
                return Some(candidate);
            }
        }
    }
    None
}

fn find_model_dir(
    home: Option<&Path>,
    env_map: &HashMap<String, String>,
) -> Option<PathBuf> {
    if let Some(override_path) = env_non_empty(env_map, "AUDITEXT_VOSK_MODEL_DIR") {
        let candidate = PathBuf::from(override_path);
        return is_valid_vosk_model(&candidate).then_some(candidate);
    }

    let mut roots = Vec::new();
    if let Some(root) = home {
        roots.extend([root.join("models/vosk"), root.join("vosk"), root.join(".cache/vosk")]);
    }
    if let Some(local_app_data) = env_non_empty(env_map, "LOCALAPPDATA") {
        roots.push(PathBuf::from(local_app_data).join("Auditext").join("vosk"));
    }
    if let Some(home) = env_non_empty(env_map, "USERPROFILE")
        .or_else(|| env_non_empty(env_map, "HOME"))
    {
        roots.push(PathBuf::from(home).join(".cache").join("vosk"));
    }

    for root in roots {
        let preferred = root.join("vosk-model-small-es-0.42");
        if is_valid_vosk_model(&preferred) {
            return Some(preferred);
        }
        if let Ok(entries) = std::fs::read_dir(&root) {
            let mut paths: Vec<PathBuf> = entries
                .filter_map(Result::ok)
                .map(|e| e.path())
                .collect();
            paths.sort();
            for entry in paths {
                let name = entry
                    .file_name()
                    .and_then(|n| n.to_str())
                    .unwrap_or_default()
                    .to_ascii_lowercase();
                if name.contains("vosk-model")
                    && name.contains("-es-")
                    && is_valid_vosk_model(&entry)
                {
                    return Some(entry);
                }
            }
        }
    }
    None
}

fn find_lib_dir(
    binary_path: &Path,
    home: Option<&Path>,
    env_map: &HashMap<String, String>,
) -> Option<PathBuf> {
    if let Some(override_path) = env_non_empty(env_map, "AUDITEXT_VOSK_LIB_DIR") {
        let candidate = PathBuf::from(override_path);
        return candidate.is_dir().then_some(candidate);
    }

    let mut candidates = Vec::new();
    if let Some(parent) = binary_path.parent() {
        candidates.push(parent.to_path_buf());
    }
    if let Some(root) = home {
        candidates.push(root.join("vosk/bin"));
        candidates.push(root.to_path_buf());
        candidates.push(root.join(".cache").join("vosk").join("lib"));
        candidates.push(root.join(".cache").join("vosk"));
        candidates.push(
            root.join(".venv")
                .join("Lib")
                .join("site-packages")
                .join("vosk"),
        );
    }
    if let Some(local_app_data) = env_non_empty(env_map, "LOCALAPPDATA") {
        candidates.push(
            PathBuf::from(local_app_data)
                .join("Auditext")
                .join("vosk")
                .join("lib"),
        );
    }

    candidates
        .into_iter()
        .find(|dir| dir.join(LIB_NAME).is_file())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn returns_missing_binary_when_override_does_not_exist() {
        let mut env_map = HashMap::new();
        env_map.insert(
            "AUDITEXT_RUST_VOICE_BIN".into(),
            "Z:/nonexistent/auditext-audio-v2.exe".into(),
        );
        let res = discover_stt_config_with(None, &env_map);
        assert_eq!(res, Err(SttDiscoveryError::MissingBinary));
    }

    #[test]
    fn discovers_portable_layout_next_to_exe_without_repo_root() {
        let root = std::env::temp_dir().join(format!("resolver-stt-portable-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        let model_dir = root.join("models").join("vosk").join("vosk-model-small-es-0.42");
        std::fs::create_dir_all(model_dir.join("conf")).unwrap();
        std::fs::write(model_dir.join("conf").join("model.conf"), b"ok").unwrap();
        std::fs::write(root.join(BINARY_NAME), b"bin").unwrap();
        std::fs::write(root.join(LIB_NAME), b"dll").unwrap();

        let env_map = HashMap::new();
        let cfg = discover_stt_config_with(Some(&root), &env_map).unwrap();
        assert_eq!(cfg.binary_path, root.join(BINARY_NAME));
        assert_eq!(cfg.model_dir, model_dir);
        assert_eq!(cfg.lib_dir.as_deref(), Some(root.as_path()));

        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn discovers_real_data_home_config() {
        let home = crate::paths::data_home().expect("definir AUDITEXT_HOME para probar Vosk");
        let cfg = discover_stt_config_with(Some(home), &HashMap::new()).unwrap();
        assert!(cfg.binary_path.is_file());
        assert!(cfg.model_dir.is_dir());
        assert!(cfg.lib_dir.is_some());
    }
}
