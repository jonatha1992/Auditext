//! Carga y guardado de configuración persistente de Resolver (config JSON).

use std::fs;
use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::audio::sources::Source;

#[derive(Clone, Default, Deserialize, Serialize)]
pub struct ResolverConfig {
    pub subject_id: Option<String>,
    #[serde(default)]
    pub audio_source: Source,
}

impl ResolverConfig {
    pub fn path(root: &Path) -> PathBuf {
        root.join("resolver-config.json")
    }

    pub fn load(path: &Path) -> io::Result<Self> {
        match fs::read(path) {
            Ok(json) => Ok(serde_json::from_slice(&json)?),
            Err(err) if err.kind() == ErrorKind::NotFound => Ok(Self::default()),
            Err(err) => Err(err),
        }
    }

    pub fn save(&self, path: &Path) -> io::Result<()> {
        fs::create_dir_all(path.parent().expect("ruta de configuración sin directorio"))?;
        let tmp = path.with_extension(format!("{}.tmp", std::process::id()));
        fs::write(&tmp, serde_json::to_vec(self)?)?;
        fs::rename(tmp, path)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn legacy_subject_loads_default_audio() {
        let config: ResolverConfig = serde_json::from_str(r#"{"subject_id":"ia"}"#).unwrap();
        assert_eq!(config.subject_id.as_deref(), Some("ia"));
        assert_eq!(config.audio_source, Source::Default);
    }

    #[test]
    fn preferences_round_trip_without_a_stale_pid() {
        let app = Source::Application { exe: r"C:\Chrome\chrome.exe".into(), pid: 42 };
        let device = Source::Device { id: "device-id".into(), name: "Auriculares".into() };
        for source in [device.clone(), app] {
            let config = ResolverConfig { subject_id: Some("ia".into()), audio_source: source };
            let encoded = serde_json::to_vec(&config).unwrap();
            let decoded: ResolverConfig = serde_json::from_slice(&encoded).unwrap();
            assert_eq!(decoded.subject_id, config.subject_id);
            let expected = match config.audio_source {
                Source::Application { exe, .. } => Source::Application { exe, pid: 0 },
                _ => device.clone(),
            };
            assert_eq!(decoded.audio_source, expected);
        }
    }
}
