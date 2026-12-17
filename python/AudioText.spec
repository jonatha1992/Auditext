# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path

CODE_ROOT = Path(SPECPATH).resolve()
REPO_ROOT = CODE_ROOT.parent
DATA_ROOT = Path(os.getenv("AUDITEXT_HOME") or REPO_ROOT).expanduser().resolve()
from PyInstaller.utils.hooks import collect_all, collect_data_files

# --- Model paths (absolute) ---
HF_HUB = os.path.join(os.environ["USERPROFILE"], ".cache", "huggingface", "hub")
WHISPER_SMALL = os.path.join(
    HF_HUB,
    "models--Systran--faster-whisper-small",
    "snapshots",
    "536b0662742c02347bc0e980a01041f333bce120",
)
TORCH_HUB = os.path.join(os.environ["USERPROFILE"], ".cache", "torch", "hub")
SILERO_VAD = os.path.join(TORCH_HUB, "snakers4_silero-vad_master")
FFMPEG_BIN = DATA_ROOT / "ffmpeg" / "bin"
voice_bins = (
    DATA_ROOT / "auditext-audio-v2.exe",
    REPO_ROOT / "rust/experiments/audio-v2-rust/target/release/auditext-audio-v2.exe",
    DATA_ROOT / ".cache/vosk/auditext-audio-v2.exe",
)
VOSK_BIN = str(next((path for path in voice_bins if path.is_file()), voice_bins[0]))
VOSK_LIB = DATA_ROOT / ".cache/vosk/lib"
VOSK_MODEL = str(DATA_ROOT / ".cache/vosk/vosk-model-small-es-0.42")
VOSK_DLLS = [
    "libvosk.dll",
    "libgcc_s_seh-1.dll",
    "libstdc++-6.dll",
    "libwinpthread-1.dll",
]

# --- Collect packages that bundle data files ---
ctk_datas, ctk_bins, ctk_hiddens = collect_all("customtkinter")
fw_datas = collect_data_files("faster_whisper")
sc_datas = collect_data_files("soundcard")

a = Analysis(
    [str(CODE_ROOT / "main.py")],
    pathex=[str(CODE_ROOT), str(REPO_ROOT)],
    binaries=[
        (os.path.join(FFMPEG_BIN, "ffmpeg.exe"), "ffmpeg/bin"),
        (os.path.join(FFMPEG_BIN, "ffprobe.exe"), "ffmpeg/bin"),
        (VOSK_BIN, "vosk/bin"),
        *[(os.path.join(VOSK_LIB, dll), "vosk/bin") for dll in VOSK_DLLS],
    ] + ctk_bins,
    datas=[
        (str(CODE_ROOT / "icons/icono.ico"), "icons"),
        (WHISPER_SMALL, "models/whisper-small"),
        (VOSK_MODEL, "models/vosk/vosk-model-small-es-0.42"),
        (str(CODE_ROOT / "presentation/views_web/templates/interview.html"), "presentation/views_web/templates"),
    ] + ctk_datas + fw_datas + sc_datas,
    hiddenimports=[
        # Audio capture
        "soundcard",
        "pycaw",
        "pycaw.pycaw",
        "comtypes",
        "comtypes.client",
        "comtypes.server",
        "comtypes.gen",
        # Transcription
        "ctranslate2",
        "faster_whisper",
        "faster_whisper.audio",
        "faster_whisper.transcribe",
        "faster_whisper.vad",
        "faster_whisper.tokenizer",
        "av",

        # Media
        "mutagen",
        "mutagen.mp3",
        "mutagen.mp4",
        "mutagen.flac",
        "mutagen.ogg",
        "pygame",
        "pygame.mixer",
        "sqlalchemy.dialects.sqlite",
        # Misc
        "psutil",
        "docx",
        "google.genai",
        "dotenv",
        "speech_recognition",
        "pyaudio",
        # Web (pywebview): ventana de Entrevista. El hook de pywebview recolecta
        # datos y DLLs; acá sumamos los módulos que se importan dinámicamente
        # (winforms -> edgechromium, y clr de pythonnet).
        "webview",
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "webview.platforms.win32",
        "clr",
    ] + ctk_hiddens,
    hookspath=[str(CODE_ROOT / "hooks")],
    hooksconfig={},
    runtime_hooks=[str(CODE_ROOT / "hooks/rthook_frozen.py")],
    excludes=[
        "matplotlib",
        "IPython",
        "jupyter",
        "notebook",
        "cv2",
        "tkinter.test",
        "xmlrpc",
        "ftplib",
        "imaplib",
        "smtplib",
        "torch",
        "torchaudio",
        "torchvision",
        "speechbrain",
        "whisperx",
        "pyannote",
        "simple_diarizer",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AudioText",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(CODE_ROOT / "icons/icono.ico")],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="AudioText",
)
