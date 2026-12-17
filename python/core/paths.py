import os
import sys
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = CODE_ROOT.parent


def data_root() -> Path:
    if override := os.getenv("AUDITEXT_HOME"):
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return REPO_ROOT


def bundle_root() -> Path | None:
    if getattr(sys, "frozen", False):
        if unpacked := getattr(sys, "_MEIPASS", None):
            return Path(unpacked)
        return Path(sys.executable).resolve().parent
    return None
