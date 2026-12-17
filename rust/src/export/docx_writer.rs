//! Escritura de documentos DOCX compatibles con el export de Python (`python-docx`).

use std::fs::File;
use std::io;
use std::path::Path;

use docx_rs::{Docx, Paragraph, Run};

/// Genera un `.docx` con título principal (`heading`) y un párrafo por cada línea no vacía,
/// replicando `_write_docx` de `presentation/controllers/files/exports.py`.
pub fn write_docx(path: &Path, heading: &str, text: &str) -> io::Result<()> {
    let mut doc = Docx::new().add_paragraph(
        Paragraph::new()
            .style("Title")
            .add_run(Run::new().add_text(heading)),
    );

    for line in text.split('\n') {
        if !line.trim().is_empty() {
            doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text(line)));
        }
    }

    pack(path, doc)
}

pub(crate) fn pack(path: &Path, doc: Docx) -> io::Result<()> {
    if let Some(parent) = path.parent().filter(|p| !p.as_os_str().is_empty()) {
        std::fs::create_dir_all(parent)?;
    }
    let file = File::create(path)?;
    doc.build()
        .pack(file)
        .map_err(|err| io::Error::other(format!("Error generando DOCX: {err}")))?;
    Ok(())
}
