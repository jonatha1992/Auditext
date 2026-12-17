//! Carpeta compartida por la app nativa y los datos de Auditext.

use std::env;
use std::ffi::OsStr;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

pub fn data_home() -> Result<&'static Path, &'static str> {
    static HOME: OnceLock<Result<PathBuf, String>> = OnceLock::new();
    HOME.get_or_init(|| {
        let exe = env::current_exe().ok();
        resolve_home(env::var_os("AUDITEXT_HOME").as_deref(), exe.as_deref().and_then(Path::parent))
    })
    .as_deref()
    .map_err(String::as_str)
}

pub fn has_override(name: &str) -> bool {
    env::var_os(name).is_some_and(|value| !value.is_empty())
}

fn resolve_home(explicit: Option<&OsStr>, exe_dir: Option<&Path>) -> Result<PathBuf, String> {
    if let Some(path) = explicit.filter(|path| !path.is_empty()) {
        let path = PathBuf::from(path);
        return if path.is_dir() {
            Ok(path)
        } else {
            Err(format!("AUDITEXT_HOME no apunta a una carpeta: {}", path.display()))
        };
    }

    exe_dir
        .and_then(|dir| dir.ancestors().find(|candidate| contains_data(candidate)))
        .map(Path::to_path_buf)
        .ok_or_else(|| "No se encontró la carpeta de datos de Auditext. Definí AUDITEXT_HOME con su ruta o usá el paquete portable con sus modelos.".into())
}

fn contains_data(dir: &Path) -> bool {
    ["auditext.db", ".env", "auditext-audio-v2.exe", "nlm.exe", ".venv/Scripts/nlm.exe"]
        .iter()
        .any(|path| dir.join(path).is_file())
        || ["resolver-fts", ".cache/resolver-fts", ".cache/vosk", ".cache/whisper", "models/whisper", "models/vosk", "rust/experiments/audio-v2-rust"]
            .iter()
            .any(|path| dir.join(path).is_dir())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn explicit_then_portable_then_ancestor_and_no_working_directory_fallback() {
        let root = env::temp_dir().join(format!("auditext-home-{}", std::process::id()));
        let checkout = root.join("checkout");
        let exe = checkout.join("target/release");
        let external = root.join("external");
        fs::create_dir_all(&exe).unwrap();
        fs::create_dir_all(&external).unwrap();
        assert!(resolve_home(None, Some(&exe)).unwrap_err().contains("AUDITEXT_HOME"));
        fs::write(checkout.join(".env"), []).unwrap();
        assert_eq!(resolve_home(None, Some(&exe)).unwrap(), checkout);
        fs::create_dir_all(exe.join("models/whisper")).unwrap();
        assert_eq!(resolve_home(None, Some(&exe)).unwrap(), exe);
        assert_eq!(resolve_home(Some(external.as_os_str()), Some(&exe)).unwrap(), external);
        assert!(resolve_home(Some(root.join("missing").as_os_str()), Some(&exe)).is_err());
        fs::remove_dir_all(root).unwrap();
    }
}
