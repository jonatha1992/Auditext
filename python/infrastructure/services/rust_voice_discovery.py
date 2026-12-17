"""Discovery of the local Rust+Vosk binary, Spanish model, and libvosk library."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import sys
from typing import Mapping

from core.paths import bundle_root, data_root

SPANISH_VOICE_MODES = frozenset({"resolver", "entrevista", "examen_oral", "prueba_oral"})
_DISABLED_VALUES = frozenset({"gemini", "off", "0", "false", "disabled"})
_BINARY_NAME = "auditext-audio-v2.exe" if sys.platform == "win32" else "auditext-audio-v2"
_LIB_NAME = (
    "libvosk.dll"
    if sys.platform == "win32"
    else ("libvosk.dylib" if sys.platform == "darwin" else "libvosk.so")
)


@dataclass(frozen=True)
class RustVoiceConfig:
    binary_path: Path
    model_dir: Path
    lib_dir: Path | None = None


def should_use_rust_voice(
    mode: str,
    answer_lang: str,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Return True when this session should try local Rust+Vosk before Gemini Live."""
    source = os.environ if env is None else env
    override = source.get("AUDITEXT_VOICE_ENGINE", "").strip().lower()
    if override in _DISABLED_VALUES:
        return False
    return answer_lang == "es" and mode in SPANISH_VOICE_MODES


def _is_valid_vosk_model(path: Path) -> bool:
    return path.is_dir() and (
        (path / "conf" / "model.conf").is_file()
        or (path / "am" / "final.mdl").is_file()
    )


def _find_binary(
    repo_root: Path,
    env: Mapping[str, str],
    bundle_root: Path | None = None,
) -> Path | None:
    override = env.get("AUDITEXT_RUST_VOICE_BIN", "").strip()
    if override:
        candidate = Path(override)
        return candidate if candidate.is_file() else None
    candidates: list[Path] = []
    if bundle_root is not None:
        candidates.extend([
            bundle_root / "vosk" / "bin" / _BINARY_NAME,
            bundle_root / _BINARY_NAME,
        ])
    candidates.extend([
        repo_root / "rust" / "experiments" / "audio-v2-rust" / "target" / "release" / _BINARY_NAME,
        repo_root / "rust" / "experiments" / "audio-v2-rust" / "target" / "debug" / _BINARY_NAME,
        repo_root / _BINARY_NAME,
        repo_root / ".cache" / "vosk" / _BINARY_NAME,
    ])
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    which_path = shutil.which("auditext-audio-v2")
    return Path(which_path) if which_path else None


def _find_model_dir(
    repo_root: Path,
    env: Mapping[str, str],
    bundle_root: Path | None = None,
) -> Path | None:
    override = env.get("AUDITEXT_VOSK_MODEL_DIR", "").strip()
    if override:
        candidate = Path(override)
        return candidate if _is_valid_vosk_model(candidate) else None

    roots: list[Path] = []
    if bundle_root is not None:
        roots.extend([
            bundle_root / "models" / "vosk",
            bundle_root / "vosk",
        ])
    roots.extend([
        repo_root / ".cache" / "vosk",
        repo_root / "models" / "vosk",
    ])
    local_app_data = env.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        roots.append(Path(local_app_data) / "Auditext" / "vosk")
    roots.append(Path.home() / ".cache" / "vosk")

    for root in roots:
        preferred = root / "vosk-model-small-es-0.42"
        if _is_valid_vosk_model(preferred):
            return preferred
        if root.is_dir():
            for entry in sorted(root.iterdir()):
                name = entry.name.lower()
                if "vosk-model" in name and "-es-" in name and _is_valid_vosk_model(entry):
                    return entry
    return None


def _find_lib_dir(
    binary_path: Path,
    repo_root: Path,
    env: Mapping[str, str],
    bundle_root: Path | None = None,
) -> Path | None:
    override = env.get("AUDITEXT_VOSK_LIB_DIR", "").strip()
    if override:
        candidate = Path(override)
        return candidate if candidate.is_dir() else None
    candidates: list[Path] = [binary_path.parent]
    if bundle_root is not None:
        candidates.extend([
            bundle_root / "vosk" / "bin",
            bundle_root,
        ])
    candidates.extend([
        repo_root / ".cache" / "vosk" / "lib",
        repo_root / ".cache" / "vosk",
        repo_root / ".venv" / "Lib" / "site-packages" / "vosk",
    ])
    local_app_data = env.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        candidates.append(Path(local_app_data) / "Auditext" / "vosk" / "lib")
    for candidate in candidates:
        if (candidate / _LIB_NAME).is_file():
            return candidate
    return None


def discover_rust_voice_config(
    repo_root: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> RustVoiceConfig | None:
    """Locate the Rust voice binary, Spanish Vosk model, and optional libvosk dir."""
    root = data_root() if repo_root is None else repo_root
    source = os.environ if env is None else env
    packaged = bundle_root()
    binary_path = _find_binary(root, source, bundle_root=packaged)
    if binary_path is None:
        return None
    model_dir = _find_model_dir(root, source, bundle_root=packaged)
    if model_dir is None:
        return None
    lib_dir = _find_lib_dir(binary_path, root, source, bundle_root=packaged)
    return RustVoiceConfig(binary_path=binary_path, model_dir=model_dir, lib_dir=lib_dir)
