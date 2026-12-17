//! Renderizado egui de la pantalla Transcripción de archivos.

use std::time::{Duration, Instant};

use eframe::egui::{
    self, Align, Button, Checkbox, CornerRadius, FontFamily, FontId, Frame, Layout, Margin,
    RichText, ScrollArea, Stroke, TextEdit, Vec2,
};

use crate::export::ExportFormat;
use crate::ui::fonts::{bold_family, semibold_family};
use crate::ui::tokens::{Palette, espacio, radio, tipo};

use super::controls::render_bottom_bar;
use super::{FilesScreenState, QueueItemStatus};

pub fn render_files_screen(ctx: &egui::Context, p: Palette, state: &mut FilesScreenState) {
    if state.running {
        ctx.request_repaint_after(Duration::from_millis(120));
    }
    handle_dropped_files(ctx, state);

    let content_w = ctx.available_rect().width();
    let pad_x = if content_w < 1100.0 {
        espacio::L as i8
    } else {
        espacio::XL as i8
    };

    render_header(ctx, p, state, pad_x);
    render_bottom_bar(ctx, p, state, pad_x);

    egui::CentralPanel::default()
        .frame(Frame::new().fill(p.bg).inner_margin(Margin::symmetric(pad_x, espacio::M as i8)))
        .show(ctx, |ui| {
            if let Some((msg, is_error)) = &state.status_banner {
                render_banner(ui, p, msg, *is_error);
                ui.add_space(espacio::S);
            }
            let avail = ui.available_size();
            let gap = espacio::M;
            let left_w = if avail.x < 860.0 { 280.0_f32 } else { 330.0 }.min(avail.x * 0.42);
            let right_w = (avail.x - left_w - gap).max(240.0);
            let body_h = avail.y.max(200.0);

            ui.horizontal_top(|ui| {
                ui.spacing_mut().item_spacing.x = gap;
                ui.allocate_ui_with_layout(
                    Vec2::new(left_w, body_h),
                    Layout::top_down(Align::Min),
                    |ui| render_queue_column(ui, p, state),
                );
                ui.allocate_ui_with_layout(
                    Vec2::new(right_w, body_h),
                    Layout::top_down(Align::Min),
                    |ui| render_transcript_column(ui, ctx, p, state),
                );
            });
        });
}

fn handle_dropped_files(ctx: &egui::Context, state: &mut FilesScreenState) {
    let dropped: Vec<_> = ctx.input(|i| {
        i.raw
            .dropped_files
            .iter()
            .filter_map(|f| f.path.clone())
            .collect()
    });
    if !dropped.is_empty() {
        state.add_paths(dropped);
    }
}

fn render_header(ctx: &egui::Context, p: Palette, state: &FilesScreenState, pad_x: i8) {
    let (dot, status_text) = if state.model_loading {
        (p.warn, "Cargando modelo Whisper")
    } else if state.running {
        (p.accent, "Transcribiendo")
    } else if state.model_loaded {
        (p.ok, "Modelo listo")
    } else {
        (p.faint, "Listo (offline)")
    };

    egui::TopBottomPanel::top("files_header")
        .exact_height(46.0)
        .show_separator_line(false)
        .frame(Frame::new().fill(p.bg).inner_margin(Margin::symmetric(pad_x, 7)))
        .show(ctx, |ui| {
            ui.horizontal_centered(|ui| {
                ui.label(
                    RichText::new("Transcripción de archivos")
                        .font(FontId::new(tipo::TITULO, bold_family()))
                        .color(p.text),
                );
                ui.add_space(espacio::M);
                let (rect, _) = ui.allocate_exact_size(Vec2::splat(8.0), egui::Sense::hover());
                ui.painter().circle_filled(rect.center(), 4.0, dot);
                ui.label(
                    RichText::new(status_text)
                        .size(tipo::ETIQUETA)
                        .color(p.muted),
                );
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    let words = state.transcript.split_whitespace().count();
                    let label = if words == 1 {
                        "1 palabra".to_owned()
                    } else {
                        format!("{words} palabras")
                    };
                    ui.label(
                        RichText::new(label)
                            .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                            .color(p.muted),
                    );
                });
            });
        });

    let rect = ctx.available_rect();
    ctx.layer_painter(egui::LayerId::new(
        egui::Order::Middle,
        egui::Id::new("files_header_divider"),
    ))
    .hline(rect.x_range(), rect.top(), Stroke::new(1.0, p.line));
}

fn render_banner(ui: &mut egui::Ui, p: Palette, msg: &str, is_error: bool) {
    let border = if is_error { p.danger } else { p.accent };
    let color = if is_error { p.danger } else { p.text };
    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, border))
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .inner_margin(Margin::symmetric(10, 6))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.label(RichText::new(msg).size(tipo::ETIQUETA).color(color));
        });
}

fn render_queue_column(ui: &mut egui::Ui, p: Palette, state: &mut FilesScreenState) {
    ui.horizontal(|ui| {
        ui.label(
            RichText::new("LISTA DE ARCHIVOS")
                .font(FontId::new(tipo::CHICO, bold_family()))
                .color(p.accent),
        );
        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            ui.label(
                RichText::new(format!("{} en cola", state.queue.len()))
                    .size(tipo::CHICO)
                    .color(p.muted),
            );
        });
    });
    ui.add_space(espacio::XS);

    let buttons_h = 36.0;
    let card_h = (ui.available_height() - buttons_h - espacio::S - 22.0).max(120.0);

    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::PANEL))
        .inner_margin(Margin::same(10))
        .show(ui, |ui| {
            ui.set_min_size(Vec2::new(ui.available_width(), card_h));
            ui.set_max_size(Vec2::new(ui.available_width(), card_h));
            if state.queue.is_empty() {
                ui.centered_and_justified(|ui| {
                    ui.vertical_centered(|ui| {
                        ui.add_space((card_h * 0.25).max(12.0));
                        ui.label(
                            RichText::new("Arrastrá tus audios aquí")
                                .font(FontId::new(tipo::CUERPO, semibold_family()))
                                .color(p.text),
                        );
                        ui.add_space(4.0);
                        ui.label(
                            RichText::new("o usá Seleccionar")
                                .size(tipo::ETIQUETA)
                                .color(p.accent),
                        );
                        ui.add_space(6.0);
                        ui.label(
                            RichText::new("MP3  •  WAV  •  M4A  •  FLAC")
                                .size(tipo::CHICO)
                                .color(p.muted),
                        );
                    });
                });
            } else {
                ScrollArea::vertical()
                    .id_salt("files_queue_scroll")
                    .auto_shrink([false, false])
                    .show(ui, |ui| {
                        ui.spacing_mut().item_spacing.y = 4.0;
                        for item in &mut state.queue {
                            let status_color = match item.status {
                                QueueItemStatus::Pending => p.muted,
                                QueueItemStatus::Processing => p.warn,
                                QueueItemStatus::Done => p.ok,
                                QueueItemStatus::Failed => p.danger,
                            };
                            Frame::new()
                                .fill(if item.selected { p.sel } else { p.sunken })
                                .stroke(Stroke::new(1.0, if item.selected { p.accent } else { p.line }))
                                .corner_radius(CornerRadius::same(radio::CONTROL))
                                .inner_margin(Margin::symmetric(8, 6))
                                .show(ui, |ui| {
                                    ui.set_width(ui.available_width());
                                    ui.horizontal(|ui| {
                                        ui.add_enabled(!state.running, Checkbox::without_text(&mut item.selected));
                                        ui.vertical(|ui| {
                                            ui.label(
                                                RichText::new(&item.file_name)
                                                    .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                                                    .color(p.text),
                                            );
                                            ui.label(
                                                RichText::new(format!("{}  •  {}", item.duration_label, item.status.label()))
                                                    .size(tipo::CHICO)
                                                    .color(status_color),
                                            );
                                        });
                                    });
                                });
                        }
                    });
            }
        });

    ui.add_space(espacio::S);
    ui.horizontal(|ui| {
        ui.spacing_mut().item_spacing.x = espacio::S;
        if ui
            .add_enabled(!state.running, action_button("Seleccionar", p.text, p.surface, p.line))
            .clicked()
        {
            state.pick_files();
        }
        if ui
            .add_enabled(
                !state.running && state.queue.iter().any(|i| i.selected),
                action_button("Quitar", p.muted, p.surface, p.line),
            )
            .clicked()
        {
            state.remove_selected();
        }
        if ui
            .add_enabled(
                !state.running && !state.queue.is_empty(),
                action_button("Limpiar", p.muted, p.surface, p.line),
            )
            .clicked()
        {
            state.clear_queue();
        }
    });
}

fn render_transcript_column(
    ui: &mut egui::Ui,
    ctx: &egui::Context,
    p: Palette,
    state: &mut FilesScreenState,
) {
    ui.horizontal(|ui| {
        ui.label(
            RichText::new("TRANSCRIPCIÓN")
                .font(FontId::new(tipo::CHICO, bold_family()))
                .color(p.accent),
        );
        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            ui.spacing_mut().item_spacing.x = espacio::XS;
            let has_text = !state.transcript.trim().is_empty();
            for fmt in [
                ExportFormat::Docx,
                ExportFormat::Vtt,
                ExportFormat::Srt,
                ExportFormat::Txt,
            ] {
                if ui
                    .add_enabled(has_text, small_button(fmt.label(), p.text, p.surface, p.line))
                    .clicked()
                {
                    state.export_current(fmt);
                }
            }
            let copied = state.copied_until.is_some_and(|until| Instant::now() < until);
            let copy_label = if copied { "Copiado" } else { "Copiar" };
            if ui
                .add_enabled(has_text, small_button(copy_label, p.text, p.surface, p.line))
                .clicked()
            {
                state.copy_transcript(ctx);
            }
        });
    });
    ui.add_space(espacio::XS);

    let card_h = (ui.available_height() - 22.0).max(150.0);
    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::PANEL))
        .inner_margin(Margin::same(10))
        .show(ui, |ui| {
            ui.set_min_size(Vec2::new(ui.available_width(), card_h));
            ui.set_max_size(Vec2::new(ui.available_width(), card_h));
            ScrollArea::vertical()
                .id_salt("files_transcript_scroll")
                .auto_shrink([false, false])
                .show(ui, |ui| {
                    let avail_w = ui.available_width();
                    let edit = TextEdit::multiline(&mut state.transcript)
                        .font(FontId::new(tipo::CUERPO, FontFamily::Proportional))
                        .text_color(p.text)
                        .frame(false)
                        .hint_text("La transcripción aparecerá aquí con marcas [MM:SS - MM:SS].")
                        .desired_width(avail_w)
                        .desired_rows(16);
                    ui.add(edit);
                });
        });
}

fn action_button(label: &str, fg: egui::Color32, bg: egui::Color32, border: egui::Color32) -> Button<'_> {
    Button::new(
        RichText::new(label)
            .font(FontId::new(tipo::ETIQUETA, semibold_family()))
            .color(fg),
    )
    .fill(bg)
    .stroke(Stroke::new(1.0, border))
    .corner_radius(CornerRadius::same(radio::CONTROL))
    .min_size(Vec2::new(84.0, 30.0))
}

fn small_button(label: &str, fg: egui::Color32, bg: egui::Color32, border: egui::Color32) -> Button<'_> {
    Button::new(
        RichText::new(label)
            .font(FontId::new(tipo::CHICO, semibold_family()))
            .color(fg),
    )
    .fill(bg)
    .stroke(Stroke::new(1.0, border))
    .corner_radius(CornerRadius::same(radio::CONTROL))
    .min_size(Vec2::new(48.0, 24.0))
}
