use eframe::egui::{
    self, Align, Button, ComboBox, CornerRadius, FontId, Frame, Layout, Margin, RichText,
    ScrollArea, Stroke, TextEdit, Vec2,
};

use crate::diligence::{Event, Outcome, rules::DEFAULT_MODEL};

use super::super::fonts::{bold_family, semibold_family};
use super::super::tokens::{Palette, espacio, radio, tipo};
use super::DiligenceScreen;

pub(super) fn render(ctx: &egui::Context, p: Palette, s: &mut DiligenceScreen) {
    let pad_x = if ctx.available_rect().width() < 1100.0 { espacio::L as i8 } else { espacio::XL as i8 };
    egui::CentralPanel::default()
        .frame(Frame::new().fill(p.bg).inner_margin(Margin::symmetric(pad_x, espacio::M as i8)))
        .show(ctx, |ui| {
            render_top_bar(ui, ctx, p, s);
            ui.add_space(espacio::S);
            render_header_form(ui, p, s);
            ui.add_space(espacio::S);
            if !s.status.is_empty() {
                render_status(ui, p, &s.status);
                ui.add_space(espacio::S);
            }
            let avail = ui.available_size();
            let gap = espacio::M;
            let cols = (avail.x - gap).max(320.0);
            let left_w = (cols * 0.36).clamp(240.0, 420.0);
            let right_w = (cols - left_w).max(260.0);
            let body_h = avail.y.max(160.0);
            ui.horizontal_top(|ui| {
                ui.spacing_mut().item_spacing.x = gap;
                ui.allocate_ui_with_layout(Vec2::new(left_w, body_h), Layout::top_down(Align::Min), |ui| {
                    render_event_list(ui, p, s);
                });
                ui.allocate_ui_with_layout(Vec2::new(right_w, body_h), Layout::top_down(Align::Min), |ui| {
                    render_event_detail(ui, p, s);
                });
            });
        });
}

fn render_top_bar(ui: &mut egui::Ui, ctx: &egui::Context, p: Palette, s: &mut DiligenceScreen) {
    let busy = s.busy();
    let has_events = !s.events.is_empty();
    let has_marked = s.events.iter().any(|e| e.outcome == Outcome::Transcribe);
    let has_text = s.events.iter().any(|e| !e.analysis_text().trim().is_empty());

    ui.horizontal_wrapped(|ui| {
        ui.vertical(|ui| {
            ui.label(RichText::new("Diligencia").font(FontId::new(tipo::DISPLAY, bold_family())).color(p.text));
            ui.label(RichText::new("Clasificá audios B-*, transcribí turnos A/B y exportá el informe Word.").font(FontId::new(tipo::ETIQUETA, egui::FontFamily::Proportional)).color(p.muted));
        });
        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            ui.spacing_mut().item_spacing.x = espacio::S;
            if ui.add_enabled(!busy && has_events, secondary_btn("Exportar Word", p)).clicked() {
                s.export_dialog(ctx);
            }
            if ui.add_enabled(!busy && has_text, secondary_btn("Sugerir", p)).clicked() {
                s.suggest(ctx);
            }
            if let Some(worker) = &s.whisper {
                if ui.add(danger_btn("Cancelar", p)).clicked() {
                    worker.cancel();
                }
            } else if ui.add_enabled(!busy && has_marked, primary_btn("Transcribir", p)).clicked() {
                s.start(ctx);
            }
            if ui.add_enabled(!busy, secondary_btn("Elegir audios", p)).clicked() {
                s.files(ctx);
            }
            if ui.add_enabled(!busy, secondary_btn("Elegir carpeta", p)).clicked() {
                s.folder(ctx);
            }
        });
    });
}

fn render_header_form(ui: &mut egui::Ui, p: Palette, s: &mut DiligenceScreen) {
    card_frame(p).show(ui, |ui| {
        egui::CollapsingHeader::new(
            RichText::new("Encabezado del informe y análisis").font(FontId::new(tipo::ETIQUETA, semibold_family())).color(p.text),
        )
        .default_open(true)
        .show(ui, |ui| {
            let compact = ui.available_width() < 860.0;
            let cols = if compact { 2 } else { 3 };
            egui::Grid::new("diligencia_header_grid").num_columns(cols * 2).spacing([espacio::S, espacio::XS]).show(ui, |ui| {
                field(ui, p, "Previo", &mut s.header.previous, 140.0);
                field(ui, p, "Elevado", &mut s.header.elevated, 140.0);
                if compact { ui.end_row(); }
                field(ui, p, "Producido N°", &mut s.header.produced, 120.0);
                if !compact { ui.end_row(); }
                field(ui, p, "N° Abonado", &mut s.header.subscriber, 140.0);
                if compact { ui.end_row(); }
                field(ui, p, "CD Abonado", &mut s.header.cd, 140.0);
                field(ui, p, "Fecha", &mut s.header.date, 120.0);
                ui.end_row();
            });
            ui.add_space(espacio::XS);
            ui.horizontal_wrapped(|ui| {
                ui.label(RichText::new("Idioma").size(tipo::ETIQUETA).color(p.muted));
                let lang_label = match s.language.as_deref() { Some("es") => "Español", Some("en") => "Inglés", _ => "Automático" };
                ComboBox::from_id_salt("diligencia_lang").selected_text(lang_label).width(105.0).show_ui(ui, |ui| {
                    ui.selectable_value(&mut s.language, Some("es".into()), "Español");
                    ui.selectable_value(&mut s.language, Some("en".into()), "Inglés");
                    ui.selectable_value(&mut s.language, None, "Automático");
                });
                ui.label(RichText::new("Palabras clave").size(tipo::ETIQUETA).color(p.muted));
                ui.add(TextEdit::singleline(&mut s.keywords).desired_width(190.0).hint_text("coma separadas"));
                ui.label(RichText::new("Ollama").size(tipo::ETIQUETA).color(p.muted));
                ui.add(TextEdit::singleline(&mut s.model).desired_width(170.0).hint_text(DEFAULT_MODEL));
            });
        });
    });
}

fn render_status(ui: &mut egui::Ui, p: Palette, status: &str) {
    Frame::new()
        .fill(p.sunken)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .inner_margin(Margin::symmetric(espacio::M as i8, espacio::S as i8))
        .show(ui, |ui| {
            ui.set_min_width(ui.available_width());
            ui.label(RichText::new(status).size(tipo::ETIQUETA).color(p.text));
        });
}

fn render_event_list(ui: &mut egui::Ui, p: Palette, s: &mut DiligenceScreen) {
    card_frame(p).show(ui, |ui| {
        ui.set_min_size(ui.available_size());
        ui.horizontal(|ui| {
            ui.label(RichText::new(format!("Audios B-* ({})", s.events.len())).font(FontId::new(tipo::TITULO, semibold_family())).color(p.text));
        });
        ui.add_space(espacio::XS);
        if s.events.is_empty() {
            ui.label(RichText::new("Elegí una carpeta o archivos B-*.wav / B-*.mp3 para empezar.").size(tipo::CUERPO).color(p.muted));
            return;
        }
        ScrollArea::vertical().id_salt("diligencia_events").auto_shrink([false, false]).show(ui, |ui| {
            for (index, event) in s.events.iter().enumerate() {
                let selected = index == s.selected;
                let fill = if selected { p.sel } else { p.sunken };
                let stroke = Stroke::new(1.0, if selected { p.accent } else { p.line });
                let resp = Frame::new()
                    .fill(fill)
                    .stroke(stroke)
                    .corner_radius(CornerRadius::same(radio::CONTROL))
                    .inner_margin(Margin::symmetric(espacio::S as i8, espacio::XS as i8))
                    .show(ui, |ui| {
                        ui.set_min_width(ui.available_width());
                        ui.label(RichText::new(event.filename()).font(FontId::new(tipo::ETIQUETA, semibold_family())).color(p.text));
                        ui.horizontal(|ui| {
                            let out_color = match event.outcome {
                                Outcome::Transcribe => p.ok,
                                Outcome::Irrelevant => p.warn,
                                Outcome::Negative => p.muted,
                            };
                            ui.label(RichText::new(event.outcome.label()).size(tipo::CHICO).color(out_color));
                            ui.label(RichText::new(format!("{:.0}s", event.duration)).size(tipo::CHICO).color(p.faint));
                            if let Some(sug) = s.suggestions.get(index).and_then(|o| o.as_ref()) {
                                ui.label(RichText::new(format!("Sug: {}", sug.proposal.label())).size(tipo::CHICO).color(p.accent));
                            }
                        });
                    })
                    .response
                    .interact(egui::Sense::click());
                if resp.clicked() {
                    s.selected = index;
                }
                ui.add_space(espacio::XS);
            }
        });
    });
}

fn render_event_detail(ui: &mut egui::Ui, p: Palette, s: &mut DiligenceScreen) {
    card_frame(p).show(ui, |ui| {
        ui.set_min_size(ui.available_size());
        let Some(event) = s.events.get_mut(s.selected) else {
            ui.label(RichText::new("Sin audio seleccionado").font(FontId::new(tipo::TITULO, semibold_family())).color(p.text));
            ui.label(RichText::new("Seleccioná un evento de la lista para clasificarlo, editar turnos A/B o revisar la sugerencia.").size(tipo::CUERPO).color(p.muted));
            return;
        };
        ui.label(RichText::new(event.filename()).font(FontId::new(tipo::TITULO, semibold_family())).color(p.text));
        render_metadata_line(ui, p, event);
        ui.add_space(espacio::XS);
        ui.horizontal_wrapped(|ui| {
            ui.label(RichText::new("Clasificación:").size(tipo::ETIQUETA).color(p.muted));
            for outcome in Outcome::ALL {
                ui.selectable_value(&mut event.outcome, outcome, outcome.label());
            }
        });
        if let Some(sug) = s.suggestions.get(s.selected).and_then(|o| o.as_ref()) {
            ui.add_space(espacio::XS);
            Frame::new().fill(p.sunken).stroke(Stroke::new(1.0, p.line)).corner_radius(CornerRadius::same(radio::CONTROL))
                .inner_margin(Margin::symmetric(espacio::S as i8, espacio::XS as i8)).show(ui, |ui| {
                    ui.horizontal_wrapped(|ui| {
                        ui.label(RichText::new(format!("Sugerencia: {} — {}", sug.proposal.label(), sug.reason)).size(tipo::ETIQUETA).color(p.accent));
                        if ui.small_button("Aplicar").clicked() {
                            event.outcome = sug.proposal.outcome();
                        }
                    });
                    if !sug.hits.is_empty() {
                        ui.label(RichText::new(format!("Claves: {}", sug.hits.join(", "))).size(tipo::CHICO).color(p.warn));
                    }
                    if !sug.summary.is_empty() {
                        ui.label(RichText::new(&sug.summary).size(tipo::ETIQUETA).color(p.text));
                    }
                });
        }
        ui.add_space(espacio::XS);
        ui.horizontal_wrapped(|ui| {
            ui.label(RichText::new("Nombre A:").size(tipo::ETIQUETA).color(p.muted));
            ui.add(TextEdit::singleline(&mut event.names[0]).desired_width(140.0));
            ui.label(RichText::new("Nombre B:").size(tipo::ETIQUETA).color(p.muted));
            ui.add(TextEdit::singleline(&mut event.names[1]).desired_width(140.0));
        });
        ui.add_space(espacio::S);
        ScrollArea::vertical().id_salt("diligencia_turns").auto_shrink([false, false]).show(ui, |ui| {
            if event.turns.is_empty() {
                ui.add(TextEdit::multiline(&mut event.transcript).desired_width(f32::INFINITY).desired_rows(8).hint_text("Transcripción del audio"));
            } else {
                for turn in &mut event.turns {
                    ui.horizontal(|ui| {
                        let label = if turn.speaker_b { "B" } else { "A" };
                        let btn_fill = if turn.speaker_b { p.sel } else { p.sunken };
                        let btn = Button::new(RichText::new(label).font(FontId::new(tipo::ETIQUETA, bold_family())).color(p.text))
                            .fill(btn_fill).stroke(Stroke::new(1.0, p.line)).min_size(Vec2::new(28.0, 24.0));
                        if ui.add(btn).on_hover_text("Alternar hablante A/B").clicked() {
                            turn.speaker_b = !turn.speaker_b;
                        }
                        ui.add(TextEdit::singleline(&mut turn.segment.text).desired_width(ui.available_width()));
                    });
                }
            }
        });
    });
}

fn render_metadata_line(ui: &mut egui::Ui, p: Palette, event: &Event) {
    let cell_label = if event.cell.is_some() { "con celda" } else { "sin celda" };
    let sidecar = if event.has_sidecar {
        format!("{} | {} -> {} | {} ({cell_label})", event.base[0], event.base[1], event.base[2], event.base[3])
    } else {
        format!("Sin archivo TXT acompañante ({:.0}s)", event.duration)
    };
    ui.label(RichText::new(sidecar).size(tipo::CHICO).color(p.muted));
}

fn field(ui: &mut egui::Ui, p: Palette, label: &str, value: &mut String, width: f32) {
    ui.label(RichText::new(label).size(tipo::ETIQUETA).color(p.muted));
    ui.add(TextEdit::singleline(value).desired_width(width));
}

fn card_frame(p: Palette) -> Frame {
    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::PANEL))
        .inner_margin(Margin::same(espacio::M as i8))
}

fn primary_btn(label: &str, p: Palette) -> Button<'_> {
    Button::new(RichText::new(label).font(FontId::new(tipo::ETIQUETA, semibold_family())).color(p.on_accent))
        .fill(p.accent).stroke(Stroke::NONE).corner_radius(CornerRadius::same(radio::CONTROL)).min_size(Vec2::new(96.0, 30.0))
}

fn secondary_btn(label: &str, p: Palette) -> Button<'_> {
    Button::new(RichText::new(label).font(FontId::new(tipo::ETIQUETA, semibold_family())).color(p.text))
        .fill(p.surface).stroke(Stroke::new(1.0, p.line)).corner_radius(CornerRadius::same(radio::CONTROL)).min_size(Vec2::new(96.0, 30.0))
}

fn danger_btn(label: &str, p: Palette) -> Button<'_> {
    Button::new(RichText::new(label).font(FontId::new(tipo::ETIQUETA, semibold_family())).color(p.on_accent))
        .fill(p.danger).stroke(Stroke::NONE).corner_radius(CornerRadius::same(radio::CONTROL)).min_size(Vec2::new(96.0, 30.0))
}
