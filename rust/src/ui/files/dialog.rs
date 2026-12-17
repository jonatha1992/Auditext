//! Diálogo nativo Win32 de selección múltiple de archivos de audio.

use std::path::PathBuf;

#[cfg(target_os = "windows")]
pub fn open_audio_files_dialog() -> Vec<PathBuf> {
    use windows::Win32::UI::Controls::Dialogs::{
        GetOpenFileNameW, OFN_ALLOWMULTISELECT, OFN_EXPLORER, OFN_FILEMUSTEXIST, OFN_NOCHANGEDIR,
        OFN_PATHMUSTEXIST, OPENFILENAMEW,
    };
    use windows::core::{PCWSTR, PWSTR};

    let filter: Vec<u16> =
        "Archivos de audio (*.mp3;*.wav;*.m4a;*.flac;*.aac;*.mp4)\0*.mp3;*.wav;*.m4a;*.flac;*.aac;*.mp4\0Todos (*.*)\0*.*\0\0"
            .encode_utf16()
            .collect();
    let title: Vec<u16> = "Seleccionar archivos de audio\0".encode_utf16().collect();
    let mut buf = vec![0u16; 32_768];

    let mut ofn = OPENFILENAMEW {
        lStructSize: std::mem::size_of::<OPENFILENAMEW>() as u32,
        lpstrFilter: PCWSTR(filter.as_ptr()),
        nFilterIndex: 1,
        lpstrFile: PWSTR(buf.as_mut_ptr()),
        nMaxFile: buf.len() as u32,
        lpstrTitle: PCWSTR(title.as_ptr()),
        Flags: OFN_ALLOWMULTISELECT
            | OFN_EXPLORER
            | OFN_FILEMUSTEXIST
            | OFN_PATHMUSTEXIST
            | OFN_NOCHANGEDIR,
        ..Default::default()
    };

    // SAFETY: todos los buffers viven hasta después de `GetOpenFileNameW`.
    let accepted = unsafe { GetOpenFileNameW(&mut ofn) }.as_bool();
    if !accepted {
        return Vec::new();
    }
    parse_win32_multi_select(&buf)
}

#[cfg(not(target_os = "windows"))]
pub fn open_audio_files_dialog() -> Vec<PathBuf> {
    Vec::new()
}

/// Parsea el buffer UTF-16 separado por NUL de `GetOpenFileNameW` con `OFN_ALLOWMULTISELECT`.
pub(crate) fn parse_win32_multi_select(buf: &[u16]) -> Vec<PathBuf> {
    let mut parts = Vec::new();
    let mut start = 0usize;
    while start < buf.len() {
        let rel_end = buf[start..].iter().position(|&c| c == 0).unwrap_or(buf.len() - start);
        if rel_end == 0 {
            break;
        }
        parts.push(String::from_utf16_lossy(&buf[start..start + rel_end]));
        start += rel_end + 1;
    }
    match parts.as_slice() {
        [] => Vec::new(),
        [single] => vec![PathBuf::from(single)],
        [dir, rest @ ..] => {
            let base = PathBuf::from(dir);
            rest.iter().map(|name| base.join(name)).collect()
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_single_and_multi_file_win32_buffers() {
        let single: Vec<u16> = "E:\\audios\\uno.wav\0\0".encode_utf16().collect();
        assert_eq!(
            parse_win32_multi_select(&single),
            vec![PathBuf::from("E:\\audios\\uno.wav")]
        );

        let multi: Vec<u16> = "E:\\audios\0uno.wav\0dos.mp3\0\0".encode_utf16().collect();
        assert_eq!(
            parse_win32_multi_select(&multi),
            vec![
                PathBuf::from("E:\\audios").join("uno.wav"),
                PathBuf::from("E:\\audios").join("dos.mp3"),
            ]
        );
    }
}
