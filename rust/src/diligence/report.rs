use std::io;
use std::path::Path;

use docx_rs::{AlignmentType, Docx, PageMargin, Paragraph, Run, RunFonts};

use super::{BASE, CELL, Event, Header, Outcome, Turn, metadata::{date, filename_date}};
use crate::export::docx_writer::pack;

pub fn export(path: &Path, header: &Header, events: &[Event]) -> io::Result<()> {
    // A4; márgenes de 2,5 cm verticales y 3 cm horizontales, en twips.
    let mut doc = Docx::new().page_size(11906, 16838)
        .page_margin(PageMargin::new().top(1417).bottom(1417).left(1701).right(1701))
        .add_paragraph(line("DILIGENCIA DE TRANSCRIPCIÓN", false).align(AlignmentType::Center));
    let previous = [header.previous.trim(), header.elevated.trim()].into_iter()
        .filter(|s| !s.is_empty()).collect::<Vec<_>>().join(" ");
    if !previous.is_empty() {
        doc = doc.add_paragraph(line(&previous, false));
    }
    doc = doc.add_paragraph(line("", false))
        .add_paragraph(line(&format!("PRODUCIDO N° {}", header.produced.trim()), true))
        .add_paragraph(line(&format!("N° ABONADO: {}", header.subscriber.trim()), true))
        .add_paragraph(line("", false))
        .add_paragraph(line(&format!("CD ABONADO: {}", header.cd.trim()), true))
        .add_paragraph(line(&format!("FECHA: {}", header.date.trim()), true));
    let mut sorted: Vec<_> = events.iter().collect();
    sorted.sort_by_cached_key(|event| (date(&event.base[3]).or_else(|| filename_date(&event.path)), stem(event).to_lowercase()));
    for event in sorted {
        doc = add_event(doc, event).add_paragraph(line("", false));
    }
    pack(path, doc.add_paragraph(line("FIN DE LOS PRODUCIDOS", true)))
}

fn stem(event: &Event) -> &str {
    event.path.file_stem().and_then(|s| s.to_str()).unwrap_or_default()
}

fn line(text: &str, bold: bool) -> Paragraph {
    let mut run = Run::new().fonts(RunFonts::new().ascii("Arial").hi_ansi("Arial")).size(24);
    if !text.is_empty() {
        run = run.add_text(text);
    }
    if bold { run = run.bold(); }
    Paragraph::new().add_run(run)
}

fn add_event(mut doc: Docx, event: &Event) -> Docx {
    doc = doc.add_paragraph(line(&format!("EVENTO DE AUDIO: {}", stem(event)), true));
    for (key, value) in BASE.into_iter().zip(&event.base) {
        doc = doc.add_paragraph(line(&format!("{key}: {value}"), false));
    }
    doc = doc.add_paragraph(line("DATOS DE LA CELDA:", false));
    if let Some(cell) = &event.cell {
        for (key, value) in CELL.into_iter().zip(cell) {
            doc = doc.add_paragraph(line(&format!("{key}: {value}"), false));
        }
    } else {
        doc = doc.add_paragraph(line("NO POSEE DATOS DE CELDA", false));
    }
    let outcome = match event.outcome {
        Outcome::Negative => "INTENTO DE COMUNICACIÓN CON RESULTADOS NEGATIVOS. –",
        Outcome::Irrelevant => "IRRELEVANTE PARA LA PRESENTE CAUSA. –",
        Outcome::Transcribe => "TRASCRIBIR",
    };
    doc = doc.add_paragraph(line(outcome, true));
    if event.outcome != Outcome::Transcribe { return doc; }
    for (speaker, name) in ['A', 'B'].into_iter().zip(&event.names) {
        if !name.is_empty() {
            doc = doc.add_paragraph(line(&format!("{speaker}: {name}"), false));
        }
    }
    if !event.turns.is_empty() {
        for (speaker, text) in merged_turns(&event.turns) {
            doc = doc.add_paragraph(line(&format!("{speaker}: {text}"), false));
        }
    } else if !event.transcript.trim().is_empty() {
        for text in event.transcript.lines() {
            doc = doc.add_paragraph(line(text, false));
        }
    }
    doc
}

fn merged_turns(turns: &[Turn]) -> Vec<(char, String)> {
    let mut merged: Vec<(char, String)> = Vec::new();
    for turn in turns {
        let speaker = if turn.speaker_b { 'B' } else { 'A' };
        let text = turn.segment.text.trim();
        if let Some((_, previous)) = merged.last_mut().filter(|(label, _)| *label == speaker) {
            if !previous.is_empty() && !text.is_empty() { previous.push(' '); }
            previous.push_str(text);
        } else {
            merged.push((speaker, text.to_owned()));
        }
    }
    merged
}
