//! Exportación de transcripciones a TXT, SRT, VTT y DOCX con paridad respecto a Python.

pub(crate) mod docx_writer;

use std::io;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use regex::Regex;

pub const TRANSCRIPT_HEADING: &str = "Transcripción de AudioText";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ExportFormat {
    Txt,
    Srt,
    Vtt,
    Docx,
}

impl ExportFormat {
    pub const fn extension(self) -> &'static str {
        match self {
            Self::Txt => "txt",
            Self::Srt => "srt",
            Self::Vtt => "vtt",
            Self::Docx => "docx",
        }
    }

    pub const fn label(self) -> &'static str {
        match self {
            Self::Txt => "TXT",
            Self::Srt => "SRT",
            Self::Vtt => "VTT",
            Self::Docx => "DOCX",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ExportOutcome {
    pub used_plain_fallback: bool,
}

fn subtitle_regex() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"^\[((?:\d{1,2}:)?\d{1,2}:\d{2})\s*-\s*((?:\d{1,2}:)?\d{1,2}:\d{2})\]\s*(.*)$")
            .expect("regex de subtítulos válida")
    })
}

fn parse_subtitle_time(time_str: &str, ms_sep: char) -> Option<String> {
    let parts: Vec<&str> = time_str.split(':').collect();
    let (hours, mins, secs) = match parts.as_slice() {
        [h, m, s] => (h.parse::<u32>().ok()?, m.parse::<u32>().ok()?, s.parse::<u32>().ok()?),
        [m, s] => (0, m.parse::<u32>().ok()?, s.parse::<u32>().ok()?),
        _ => return None,
    };
    Some(format!("{hours:02}:{mins:02}:{secs:02}{ms_sep}000"))
}

/// Convierte marcas `[MM:SS - MM:SS] texto` o `[HH:MM:SS - HH:MM:SS] texto` a formato SRT.
pub fn text_to_srt(text: &str) -> String {
    let re = subtitle_regex();
    let mut parts = Vec::new();
    let mut index = 1usize;
    for line in text.trim().split('\n') {
        if let Some(caps) = re.captures(line.trim())
            && let (Some(start), Some(end)) = (
                parse_subtitle_time(&caps[1], ','),
                parse_subtitle_time(&caps[2], ','),
            )
        {
            let content = &caps[3];
            parts.push(format!("{index}\n{start} --> {end}\n{content}\n"));
            index += 1;
        }
    }
    parts.join("\n")
}

/// Convierte marcas `[MM:SS - MM:SS] texto` o `[HH:MM:SS - HH:MM:SS] texto` a formato WebVTT.
pub fn text_to_vtt(text: &str) -> String {
    let re = subtitle_regex();
    let mut parts = vec!["WEBVTT\n".to_owned()];
    for line in text.trim().split('\n') {
        if let Some(caps) = re.captures(line.trim())
            && let (Some(start), Some(end)) = (
                parse_subtitle_time(&caps[1], '.'),
                parse_subtitle_time(&caps[2], '.'),
            )
        {
            let content = &caps[3];
            parts.push(format!("\n{start} --> {end}\n{content}\n"));
        }
    }
    parts.join("\n")
}

/// Escribe el archivo en el formato elegido, replicando los respaldos de Python cuando no hay marcas.
pub fn export_text(
    format: ExportFormat,
    heading: &str,
    text: &str,
    path: &Path,
) -> io::Result<ExportOutcome> {
    if let Some(parent) = path.parent()
        && !parent.as_os_str().is_empty()
    {
        std::fs::create_dir_all(parent)?;
    }
    match format {
        ExportFormat::Txt => {
            std::fs::write(path, text.as_bytes())?;
            Ok(ExportOutcome {
                used_plain_fallback: false,
            })
        }
        ExportFormat::Srt => {
            let srt = text_to_srt(text);
            if srt.trim().is_empty() {
                std::fs::write(path, text.as_bytes())?;
                Ok(ExportOutcome {
                    used_plain_fallback: true,
                })
            } else {
                std::fs::write(path, srt.as_bytes())?;
                Ok(ExportOutcome {
                    used_plain_fallback: false,
                })
            }
        }
        ExportFormat::Vtt => {
            let vtt = text_to_vtt(text);
            if vtt.trim().len() <= 7 {
                let fallback = format!("WEBVTT\n\n{text}");
                std::fs::write(path, fallback.as_bytes())?;
                Ok(ExportOutcome {
                    used_plain_fallback: true,
                })
            } else {
                std::fs::write(path, vtt.as_bytes())?;
                Ok(ExportOutcome {
                    used_plain_fallback: false,
                })
            }
        }
        ExportFormat::Docx => {
            docx_writer::write_docx(path, heading, text)?;
            Ok(ExportOutcome {
                used_plain_fallback: false,
            })
        }
    }
}

/// Limpia un nombre de registro para proponerlo como nombre de archivo válido en Windows.
pub fn suggested_filename(file_name: &str, format: ExportFormat) -> String {
    let base = file_name.trim();
    let stem = strip_known_extension(base);
    let cleaned: String = stem
        .chars()
        .map(|c| match c {
            '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*' => '_',
            c if c.is_control() => ' ',
            _ => c,
        })
        .collect();
    let trimmed = cleaned.trim().trim_matches('.');
    let short: String = trimmed.chars().take(80).collect();
    let final_stem = if short.trim().is_empty() {
        "transcripcion"
    } else {
        short.trim()
    };
    format!("{final_stem}.{}", format.extension())
}

fn strip_known_extension(name: &str) -> &str {
    let Some((stem, ext)) = name.rsplit_once('.') else {
        return name;
    };
    let is_ext = (2..=5).contains(&ext.len()) && ext.chars().all(|c| c.is_ascii_alphanumeric());
    if !stem.is_empty() && is_ext {
        stem
    } else {
        name
    }
}

#[cfg(target_os = "windows")]
pub fn save_file_dialog(default_name: &str, format: ExportFormat) -> Option<PathBuf> {
    use windows::Win32::UI::Controls::Dialogs::{
        GetSaveFileNameW, OFN_NOCHANGEDIR, OFN_OVERWRITEPROMPT, OFN_PATHMUSTEXIST, OPENFILENAMEW,
    };
    use windows::core::{PCWSTR, PWSTR};

    let filter_str = match format {
        ExportFormat::Txt => "Archivo de texto (*.txt)\0*.txt\0Todos (*.*)\0*.*\0\0",
        ExportFormat::Srt => "Subtítulos SRT (*.srt)\0*.srt\0Todos (*.*)\0*.*\0\0",
        ExportFormat::Vtt => "Subtítulos VTT (*.vtt)\0*.vtt\0Todos (*.*)\0*.*\0\0",
        ExportFormat::Docx => "Documento de Word (*.docx)\0*.docx\0Todos (*.*)\0*.*\0\0",
    };
    let filter: Vec<u16> = filter_str.encode_utf16().collect();
    let title: Vec<u16> = "Guardar transcripción como\0".encode_utf16().collect();
    let def_ext: Vec<u16> = format!("{}\0", format.extension()).encode_utf16().collect();

    let mut file_buf = vec![0u16; 1024];
    for (slot, unit) in file_buf.iter_mut().zip(default_name.encode_utf16()) {
        *slot = unit;
    }

    let mut ofn = OPENFILENAMEW {
        lStructSize: std::mem::size_of::<OPENFILENAMEW>() as u32,
        lpstrFilter: PCWSTR(filter.as_ptr()),
        nFilterIndex: 1,
        lpstrFile: PWSTR(file_buf.as_mut_ptr()),
        nMaxFile: file_buf.len() as u32,
        lpstrTitle: PCWSTR(title.as_ptr()),
        lpstrDefExt: PCWSTR(def_ext.as_ptr()),
        Flags: OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR,
        ..Default::default()
    };

    // SAFETY: todos los punteros en `ofn` viven hasta después de `GetSaveFileNameW`.
    let accepted = unsafe { GetSaveFileNameW(&mut ofn) }.as_bool();
    if !accepted {
        return None;
    }
    let len = file_buf.iter().position(|&c| c == 0).unwrap_or(file_buf.len());
    let selected = String::from_utf16_lossy(&file_buf[..len]);
    if selected.trim().is_empty() {
        None
    } else {
        Some(PathBuf::from(selected))
    }
}

#[cfg(not(target_os = "windows"))]
pub fn save_file_dialog(_default_name: &str, _format: ExportFormat) -> Option<PathBuf> {
    None
}

#[cfg(test)]
mod tests;
