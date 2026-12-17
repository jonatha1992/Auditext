//! Pruebas de exportación TXT, SRT, VTT y DOCX.

use super::*;

fn temp_dir(tag: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("resolver-export-{tag}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

#[test]
fn subtitle_exports_match_python_formatting() {
    let sample = "[00:00 - 00:05] Hola mundo\nlinea sin tiempo\n[1:02:03 - 1:02:10] Segundo bloque";
    assert_eq!(
        text_to_srt(sample),
        "1\n00:00:00,000 --> 00:00:05,000\nHola mundo\n\n2\n01:02:03,000 --> 01:02:10,000\nSegundo bloque\n"
    );
    assert_eq!(
        text_to_vtt(sample),
        "WEBVTT\n\n\n00:00:00.000 --> 00:00:05.000\nHola mundo\n\n\n01:02:03.000 --> 01:02:10.000\nSegundo bloque\n"
    );
}

#[test]
fn exports_handle_plain_text_fallback_and_docx_creation() {
    let dir = temp_dir("all");
    let plain = "Primer párrafo de prueba.\n\nSegundo párrafo con acentos: áéíóú ñ.";

    let txt_path = dir.join("out.txt");
    let txt_out = export_text(ExportFormat::Txt, TRANSCRIPT_HEADING, plain, &txt_path).unwrap();
    assert!(!txt_out.used_plain_fallback);
    assert_eq!(std::fs::read_to_string(&txt_path).unwrap(), plain);

    let srt_path = dir.join("out.srt");
    let srt_out = export_text(ExportFormat::Srt, TRANSCRIPT_HEADING, plain, &srt_path).unwrap();
    assert!(srt_out.used_plain_fallback);
    assert_eq!(std::fs::read_to_string(&srt_path).unwrap(), plain);

    let vtt_path = dir.join("out.vtt");
    let vtt_out = export_text(ExportFormat::Vtt, TRANSCRIPT_HEADING, plain, &vtt_path).unwrap();
    assert!(vtt_out.used_plain_fallback);
    assert_eq!(
        std::fs::read_to_string(&vtt_path).unwrap(),
        format!("WEBVTT\n\n{plain}")
    );

    let docx_path = dir.join("out.docx");
    let docx_out = export_text(ExportFormat::Docx, TRANSCRIPT_HEADING, plain, &docx_path).unwrap();
    assert!(!docx_out.used_plain_fallback);
    let bytes = std::fs::read(&docx_path).unwrap();
    assert!(bytes.starts_with(b"PK"), "DOCX debe ser un contenedor ZIP válido");
    assert!(bytes.len() > 500);

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn suggested_filename_sanitizes_windows_characters() {
    assert_eq!(
        suggested_filename("Resolución: ¿Qué es A/B?", ExportFormat::Docx),
        "Resolución_ ¿Qué es A_B_.docx"
    );
    assert_eq!(
        suggested_filename("   ", ExportFormat::Txt),
        "transcripcion.txt"
    );
}

fn normalize_eol(bytes: &[u8]) -> Vec<u8> {
    // En Windows, Python `open(..., "w", encoding="utf-8")` traduce `\n` a `\r\n` (CRLF),
    // mientras que Rust `std::fs::write` escribe `\n` (LF) directo.
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'\r' && bytes.get(i + 1) == Some(&b'\n') {
            out.push(b'\n');
            i += 2;
        } else {
            out.push(bytes[i]);
            i += 1;
        }
    }
    out
}

fn extract_docx_paragraphs(docx_path: &Path) -> Vec<String> {
    use std::io::Read;
    let file = std::fs::File::open(docx_path).unwrap();
    let mut archive = zip::ZipArchive::new(file).unwrap();
    let mut doc_xml = archive.by_name("word/document.xml").unwrap();
    let mut xml = String::new();
    doc_xml.read_to_string(&mut xml).unwrap();

    let p_re = Regex::new(r"(?s)<w:p(?:\s[^>]*)?>(.*?)</w:p>").unwrap();
    let t_re = Regex::new(r"(?s)<w:t(?:\s[^>]*)?>(.*?)</w:t>").unwrap();
    p_re.captures_iter(&xml)
        .map(|p_cap| {
            let mut text = String::new();
            for t_cap in t_re.captures_iter(&p_cap[1]) {
                text.push_str(&t_cap[1]);
            }
            text.replace("&amp;", "&")
                .replace("&lt;", "<")
                .replace("&gt;", ">")
                .replace("&quot;", "\"")
                .replace("&apos;", "'")
        })
        .collect()
}

#[test]
fn python_export_parity_fixtures() {
    let fixtures_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join("fixtures")
        .join("exports");
    let out_dir = temp_dir("python-parity");

    for case in ["case1_mmss", "case2_hmmss", "case3_plain"] {
        let input = std::fs::read_to_string(fixtures_dir.join(format!("{case}.input.txt"))).unwrap();

        for (ext, fmt) in [
            ("txt", ExportFormat::Txt),
            ("srt", ExportFormat::Srt),
            ("vtt", ExportFormat::Vtt),
        ] {
            let rs_path = out_dir.join(format!("{case}.{ext}"));
            export_text(fmt, TRANSCRIPT_HEADING, &input, &rs_path).unwrap();
            let rs_bytes = std::fs::read(&rs_path).unwrap();
            let py_bytes = std::fs::read(fixtures_dir.join(format!("{case}.{ext}"))).unwrap();
            assert_eq!(
                normalize_eol(&rs_bytes),
                normalize_eol(&py_bytes),
                "Paridad {ext} falló para {case}"
            );
        }

        let docx_path = out_dir.join(format!("{case}.docx"));
        export_text(ExportFormat::Docx, TRANSCRIPT_HEADING, &input, &docx_path).unwrap();
        let rs_paragraphs = extract_docx_paragraphs(&docx_path);
        let py_paragraphs_raw =
            std::fs::read_to_string(fixtures_dir.join(format!("{case}.docx.paragraphs.txt"))).unwrap();
        let py_paragraphs: Vec<String> = py_paragraphs_raw.lines().map(str::to_owned).collect();
        assert_eq!(
            rs_paragraphs,
            py_paragraphs,
            "Paridad DOCX (párrafos w:t) falló para {case}"
        );
    }

    let _ = std::fs::remove_dir_all(&out_dir);
}
