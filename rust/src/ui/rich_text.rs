//! Renderizado de texto enriquecido con negritas para marcas `**clave**`.

use eframe::egui::text::LayoutJob;
use eframe::egui::{Color32, FontId, TextFormat};

use super::fonts::{bold_family, semibold_family};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TextSpan<'a> {
    pub text: &'a str,
    pub bold: bool,
}

/// Parsea marcas `**negrita**` inline sin perder texto si un delimitador queda
/// abierto durante el streaming.
pub fn parse_bold_spans(input: &str) -> Vec<TextSpan<'_>> {
    let mut spans = Vec::new();
    let mut rest = input;
    let mut bold = false;

    while let Some(pos) = rest.find("**") {
        if pos > 0 {
            spans.push(TextSpan {
                text: &rest[..pos],
                bold,
            });
        }
        rest = &rest[pos + 2..];
        bold = !bold;
    }

    if !rest.is_empty() {
        spans.push(TextSpan { text: rest, bold });
    }
    spans
}

pub fn strip_bold_markers(input: &str) -> String {
    input.replace("**", "")
}

pub fn build_answer_layout_job(
    text: &str,
    size: f32,
    base_color: Color32,
    emphasis_color: Color32,
    wrap_width: f32,
) -> LayoutJob {
    let mut job = LayoutJob::default();
    job.wrap.max_width = wrap_width.max(120.0);

    let normal_format = TextFormat {
        font_id: FontId::new(size, semibold_family()),
        color: base_color,
        line_height: Some(size * 1.42),
        ..Default::default()
    };
    let bold_format = TextFormat {
        font_id: FontId::new(size, bold_family()),
        color: emphasis_color,
        line_height: Some(size * 1.42),
        ..Default::default()
    };

    for span in parse_bold_spans(text) {
        let fmt = if span.bold {
            bold_format.clone()
        } else {
            normal_format.clone()
        };
        job.append(span.text, 0.0, fmt);
    }

    job
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_inline_bold_and_unclosed_streaming_span() {
        let spans = parse_bold_spans("El **F1-score** mide **precisión");
        assert_eq!(
            spans,
            vec![
                TextSpan { text: "El ", bold: false },
                TextSpan { text: "F1-score", bold: true },
                TextSpan { text: " mide ", bold: false },
                TextSpan { text: "precisión", bold: true },
            ]
        );
    }

    #[test]
    fn strips_markers_for_clipboard() {
        assert_eq!(
            strip_bold_markers("Usa **F1** con clases **desbalanceadas**."),
            "Usa F1 con clases desbalanceadas."
        );
    }
}
