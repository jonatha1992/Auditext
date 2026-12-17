use std::fs;
use std::io::{Read, Write};
use std::net::TcpListener;
use std::path::PathBuf;
use std::thread;

use crate::files::TranscriptSegment;

use super::{
    Event, Header, Outcome, Turn, load_paths, report,
    rules::{Proposal, ollama_client, rules},
    scan_folder,
};

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("auditext_diligence_{name}_{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    dir
}

fn extract_docx_texts(path: &std::path::Path) -> Vec<String> {
    let file = fs::File::open(path).unwrap();
    let mut archive = zip::ZipArchive::new(file).unwrap();
    let mut xml = String::new();
    archive.by_name("word/document.xml").unwrap().read_to_string(&mut xml).unwrap();
    let mut paragraphs = Vec::new();
    let mut rest = xml.as_str();
    while let Some(start) = find_element(rest, "<w:p") {
        let after = &rest[start..];
        let end = after.find("</w:p>").unwrap_or(after.len());
        let mut body = &after[..end];
        let mut text = String::new();
        while let Some(idx) = find_element(body, "<w:t") {
            let after_tag = &body[idx..];
            let Some(gt) = after_tag.find('>') else { break };
            let content = &after_tag[gt + 1..];
            let Some(close) = content.find("</w:t>") else { break };
            text.push_str(&content[..close]);
            body = &content[close + 6..];
        }
        paragraphs.push(text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"));
        rest = &after[end..];
    }
    paragraphs
}

/// Busca la etiqueta exacta (`<w:p` y no `<w:pPr`).
fn find_element(xml: &str, tag: &str) -> Option<usize> {
    let mut offset = 0;
    while let Some(idx) = xml[offset..].find(tag) {
        let pos = offset + idx;
        if matches!(xml.as_bytes().get(pos + tag.len()), Some(b'>' | b' ')) {
            return Some(pos);
        }
        offset = pos + tag.len();
    }
    None
}

#[test]
fn scan_folder_parses_sidecars_utf8_win1252_and_sorts() {
    let dir = temp_dir("scan");
    let a = dir.join("B-112233-2026-05-02-101500-01.wav");
    let b = dir.join("B-112233-2026-05-01-090000-02.mp3");
    let ignored = dir.join("nota.wav");
    fs::write(&a, b"RIFF").unwrap();
    fs::write(&b, b"ID3").unwrap();
    fs::write(&ignored, b"RIFF").unwrap();

    let sidecar_a = "\u{feff}Dirección: Saliente\nOrigen: 112233\nDestino: 445566\nInicio: 02/05/2026 10:15:00\nFin: 02/05/2026 10:15:35\nDatos de la celda:\nTecnología: 4G\nCalle: Corrientes\nNúmero: 1234\nLocalidad: CABA\nProvincia: Buenos Aires\nLatitud: -34.60\nLongitud: -58.38\nAzimuth: 120\nRadio Cobertura: 500\n";
    fs::write(a.with_extension("txt"), sidecar_a).unwrap();
    let (win1252, _, _) = encoding_rs::WINDOWS_1252.encode("Dirección: Entrante\nOrigen: 999\nDestino: 112233\nInicio: 01/05/2026 09:00:00\nFin: 01/05/2026 09:00:15\n");
    fs::write(b.with_extension("txt"), win1252.as_ref()).unwrap();

    let events = scan_folder(&dir).unwrap();
    assert_eq!(events.len(), 2);
    assert_eq!(events[0].filename(), "B-112233-2026-05-01-090000-02.mp3");
    assert_eq!(events[0].outcome, Outcome::Negative);
    assert_eq!(events[0].duration, 15.0);
    assert!(events[0].cell.is_none());

    assert_eq!(events[1].filename(), "B-112233-2026-05-02-101500-01.wav");
    assert_eq!(events[1].outcome, Outcome::Transcribe);
    assert_eq!(events[1].duration, 35.0);
    assert_eq!(events[1].cell.as_ref().unwrap()[0], "4G");
    assert_eq!(events[1].cell.as_ref().unwrap()[2], "1234");
    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn load_paths_without_sidecar_uses_filename_date() {
    let dir = temp_dir("nosidecar");
    let later = dir.join("B-1-2026-05-02-120000-01.wav");
    let earlier = dir.join("B-1-2026-05-01-080000-01.wav");
    fs::write(&later, b"").unwrap();
    fs::write(&earlier, b"").unwrap();
    let events = load_paths(vec![later, earlier]).unwrap();
    assert_eq!(events.len(), 2);
    assert!(!events[0].has_sidecar);
    assert_eq!(events[0].filename(), "B-1-2026-05-01-080000-01.wav");
    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn rules_match_python_parity() {
    let kw = rules("Trajo el paquete y gendarmeria estaba cerca", 12.0, "deposito");
    assert_eq!(kw.proposal, Proposal::Review);
    assert!(kw.hits.iter().any(|h| h == "paquete"));
    assert!(kw.hits.iter().any(|h| h == "gendarmería"));

    let boundary = rules("Llevamos la canasta al parque con amigos", 12.0, "");
    assert!(boundary.hits.is_empty());
    assert_eq!(boundary.proposal, Proposal::Transcribe);

    assert_eq!(rules("Hola si", 10.0, "").proposal, Proposal::Negative);
    assert_eq!(rules("El número que usted marcó no se encuentra disponible", 15.0, "").proposal, Proposal::Negative);
    assert_eq!(rules("Hola che bueno dale chau uno dos", 10.0, "").proposal, Proposal::Negative);
    assert_eq!(rules("Nos encontramos mañana en la oficina central", 30.0, "").proposal, Proposal::Transcribe);
    assert_eq!(rules("Nos encontramos mañana en la oficina central", 75.0, "").proposal, Proposal::Review);
}

#[test]
fn ollama_client_parses_response_and_handles_errors() {
    let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
    let client = ollama_client().unwrap();

    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let addr = listener.local_addr().unwrap();
    let server = thread::spawn(move || {
        let (mut stream, _) = listener.accept().unwrap();
        let mut buf = [0u8; 2048];
        let _ = stream.read(&mut buf);
        let inner = r#"{"summary":"Coordinan entrega","personas":["Juan"],"lugares":[],"horarios":["18:00"],"propuesta":"negative"}"#;
        let body = format!(r#"{{"response":{}}}"# , serde_json::to_string(inner).unwrap());
        let resp = format!("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{body}", body.len());
        stream.write_all(resp.as_bytes()).unwrap();
    });

    let mut sug = rules("Trajo el paquete a las seis", 30.0, "");
    rt.block_on(sug.with_ollama_endpoint(&client, &format!("http://{addr}/api/generate"), "Trajo el paquete a las seis", 30.0, "qwen2.5:7b-instruct")).unwrap();
    server.join().unwrap();
    assert_eq!(sug.proposal, Proposal::Review);
    assert_eq!(sug.summary, "Coordinan entrega");

    let dead_port = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
    let mut sug2 = rules("Nos vemos mañana en la esquina", 25.0, "");
    let err = rt.block_on(sug2.with_ollama_endpoint(&client, &format!("http://127.0.0.1:{dead_port}/api/generate"), "Nos vemos mañana", 25.0, "qwen2.5:7b-instruct")).unwrap_err();
    assert!(err.contains("Ollama"), "mensaje inesperado: {err}");
}

#[test]
fn report_docx_matches_expected_structure() {
    let dir = temp_dir("report");
    let out = dir.join("informe.docx");
    let header = Header {
        previous: "PREVIO 123".into(),
        elevated: "ELEVADO 456".into(),
        produced: "01".into(),
        subscriber: "1122334455".into(),
        cd: "CD-01".into(),
        date: "17/12/2026".into(),
    };
    let events = vec![
        Event {
            path: PathBuf::from("B-112233-2026-05-01-090000-01.wav"),
            base: ["Entrante".into(), "111".into(), "222".into(), "01/05/2026 09:00:00".into(), "01/05/2026 09:00:10".into()],
            cell: None,
            has_sidecar: true,
            duration: 10.0,
            outcome: Outcome::Negative,
            names: Default::default(),
            transcript: String::new(),
            turns: Vec::new(),
        },
        Event {
            path: PathBuf::from("B-112233-2026-05-01-100000-02.wav"),
            base: ["Saliente".into(), "222".into(), "333".into(), "01/05/2026 10:00:00".into(), "01/05/2026 10:00:40".into()],
            cell: Some(["4G".into(), "Mitre".into(), "100".into(), "CABA".into(), "BA".into(), "-34".into(), "-58".into(), "90".into(), "300".into()]),
            has_sidecar: true,
            duration: 40.0,
            outcome: Outcome::Transcribe,
            names: ["Juan".into(), "Pedro".into()],
            transcript: String::new(),
            turns: vec![
                Turn { segment: TranscriptSegment { start_secs: 0.0, end_secs: 2.0, text: "Hola".into() }, speaker_b: false },
                Turn { segment: TranscriptSegment { start_secs: 2.0, end_secs: 4.0, text: "todo bien".into() }, speaker_b: false },
                Turn { segment: TranscriptSegment { start_secs: 4.0, end_secs: 6.0, text: "Sí, perfecto".into() }, speaker_b: true },
            ],
        },
    ];
    report::export(&out, &header, &events).unwrap();
    let texts = extract_docx_texts(&out);
    assert_eq!(texts[0], "DILIGENCIA DE TRANSCRIPCIÓN");
    assert_eq!(texts[1], "PREVIO 123 ELEVADO 456");
    assert!(texts.contains(&"PRODUCIDO N° 01".to_owned()));
    assert!(texts.contains(&"NO POSEE DATOS DE CELDA".to_owned()));
    assert!(texts.contains(&"INTENTO DE COMUNICACIÓN CON RESULTADOS NEGATIVOS. –".to_owned()));
    assert!(texts.contains(&"TRASCRIBIR".to_owned()));
    assert!(texts.contains(&"A: Juan".to_owned()));
    assert!(texts.contains(&"B: Pedro".to_owned()));
    assert!(texts.contains(&"A: Hola todo bien".to_owned()));
    assert!(texts.contains(&"B: Sí, perfecto".to_owned()));
    assert_eq!(texts.last().unwrap(), "FIN DE LOS PRODUCIDOS");
    let _ = fs::remove_dir_all(&dir);
}
