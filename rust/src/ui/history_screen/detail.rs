//! Panel de detalle, acciones de copia, exportación y confirmación de borrado.

use std::path::Path;
use std::process::Command;
use std::time::{Duration, Instant};

use eframe::egui::{
    self, Align, Button, CornerRadius, FontFamily, FontId, Frame, Label, Layout, Margin, RichText,
    ScrollArea, Stroke, Vec2,
};

use crate::export::{ExportFormat, TRANSCRIPT_HEADING, suggested_filename};
use crate::ui::fonts::{bold_family, semibold_family};
use crate::ui::tokens::{Palette, espacio, radio, tipo};

use super::store::{HistoryDetail, is_local_audio_file};

pub enum DetailAction {
    None,
    Export(ExportFormat),
    ConfirmDelete { id: i64, file_path: String },
    Status { message: String, is_error: bool },
}

pub fn render_detail_column(
    ui: &mut egui::Ui,
    ctx: &egui::Context,
    p: Palette,
    detail: Option<&HistoryDetail>,
    confirm_delete_id: &mut Option<i64>,
    copied_until: &mut Option<Instant>,
    status_banner: Option<&(String, bool)>,
) -> DetailAction {
    let Some(detail) = detail else {
        render_empty_detail(ui, p);
        return DetailAction::None;
    };

    let mut action = DetailAction::None;
    let has_text = !detail.transcription.trim().is_empty();
    let has_summary = !detail.summary.trim().is_empty();
    let word_count = detail.transcription.split_whitespace().count();
    let has_local_audio = is_local_audio_file(&detail.file_path);

    let title = if detail.file_name.trim().is_empty() {
        "Sin título"
    } else {
        detail.file_name.trim()
    };
    ui.add(
        Label::new(
            RichText::new(title)
                .font(FontId::new(tipo::TITULO, bold_family()))
                .color(p.text),
        )
        .wrap(),
    );
    ui.add_space(2.0);

    let meta = format_meta_line(detail, word_count);
    ui.label(
        RichText::new(meta)
            .font(FontId::new(tipo::CHICO, FontFamily::Proportional))
            .color(p.muted),
    );
    if has_local_audio {
        ui.add_space(espacio::XS);
        ui.horizontal(|ui| {
            ui.label(
                RichText::new("Audio local disponible (reproductor integrado pendiente)")
                    .font(FontId::new(tipo::CHICO, FontFamily::Proportional))
                    .color(p.faint),
            );
            let open_btn = small_button("Abrir audio", p.text, p.surface, p.line);
            if ui.add(open_btn).clicked()
                && let Err(err) = open_file_in_os(Path::new(&detail.file_path))
            {
                action = DetailAction::Status {
                    message: err,
                    is_error: true,
                };
            }
        });
    }

    ui.add_space(espacio::S);

    let confirm_open = *confirm_delete_id == Some(detail.id);
    let footer_reserve = if confirm_open { 136.0 } else { 52.0 };
    let content_h = (ui.available_height() - footer_reserve).max(160.0);
    let available_w = ui.available_width();

    if has_summary && available_w >= 680.0 {
        let gap = espacio::M;
        let left_w = ((available_w - gap) * 0.6).floor();
        let right_w = (available_w - gap - left_w).max(180.0);
        ui.horizontal_top(|ui| {
            ui.spacing_mut().item_spacing.x = gap;
            ui.allocate_ui_with_layout(
                Vec2::new(left_w, content_h),
                Layout::top_down(Align::Min),
                |ui| render_text_pane(ui, p, "TEXTO TRANSCRITO", p.accent, Some(word_count), &detail.transcription, "hist_txt"),
            );
            ui.allocate_ui_with_layout(
                Vec2::new(right_w, content_h),
                Layout::top_down(Align::Min),
                |ui| render_text_pane(ui, p, "RESUMEN", p.warn, None, &detail.summary, "hist_sum"),
            );
        });
    } else {
        let pane_h = if has_summary {
            (content_h * 0.62).max(110.0)
        } else {
            content_h
        };
        ui.allocate_ui_with_layout(
            Vec2::new(available_w, pane_h),
            Layout::top_down(Align::Min),
            |ui| render_text_pane(ui, p, "TEXTO TRANSCRITO", p.accent, Some(word_count), &detail.transcription, "hist_txt"),
        );
        if has_summary {
            ui.add_space(espacio::S);
            let sum_h = (content_h - pane_h - espacio::S).max(90.0);
            ui.allocate_ui_with_layout(
                Vec2::new(available_w, sum_h),
                Layout::top_down(Align::Min),
                |ui| render_text_pane(ui, p, "RESUMEN", p.warn, None, &detail.summary, "hist_sum"),
            );
        }
    }

    ui.add_space(espacio::S);
    if confirm_open {
        ui.add(
            Label::new(
                RichText::new(delete_confirmation_text(&detail.file_name))
                    .font(FontId::new(tipo::CHICO, FontFamily::Proportional))
                    .color(p.warn),
            )
            .wrap(),
        );
        ui.add_space(espacio::XS);
    }
    if let Some(a) = render_action_bar(
        ui,
        ctx,
        p,
        detail,
        has_text,
        confirm_delete_id,
        copied_until,
    ) {
        action = a;
    }

    if let Some((msg, is_error)) = status_banner {
        ui.add_space(espacio::XS);
        ui.label(
            RichText::new(msg)
                .font(FontId::new(tipo::CHICO, FontFamily::Proportional))
                .color(if *is_error { p.danger } else { p.muted }),
        );
    }

    action
}

fn render_empty_detail(ui: &mut egui::Ui, p: Palette) {
    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::PANEL))
        .inner_margin(Margin::same(espacio::XL as i8))
        .show(ui, |ui| {
            let size = ui.available_size();
            ui.set_min_size(size);
            ui.centered_and_justified(|ui| {
                ui.label(
                    RichText::new("Seleccioná una transcripción para ver sus detalles.")
                        .font(FontId::new(tipo::CUERPO, semibold_family()))
                        .color(p.muted),
                );
            });
        });
}

fn render_text_pane(
    ui: &mut egui::Ui,
    p: Palette,
    title: &str,
    title_color: egui::Color32,
    word_count: Option<usize>,
    content: &str,
    scroll_id: &str,
) {
    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::PANEL))
        .inner_margin(Margin::symmetric(14, 10))
        .show(ui, |ui| {
            let inner = ui.available_size();
            ui.set_min_size(inner);
            ui.set_max_size(inner);
            ui.horizontal(|ui| {
                ui.label(
                    RichText::new(title)
                        .font(FontId::new(10.5, bold_family()))
                        .color(title_color),
                );
                if let Some(words) = word_count {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        ui.label(
                            RichText::new(format!("{words} palabras"))
                                .font(FontId::new(tipo::CHICO, FontFamily::Proportional))
                                .color(p.muted),
                        );
                    });
                }
            });
            ui.add_space(espacio::XS);
            Frame::new()
                .fill(p.sunken)
                .corner_radius(CornerRadius::same(radio::CONTROL))
                .inner_margin(Margin::same(10))
                .show(ui, |ui| {
                    let body_h = ui.available_height().max(40.0);
                    ScrollArea::vertical()
                        .id_salt(scroll_id)
                        .max_height(body_h)
                        .auto_shrink([false, false])
                        .show(ui, |ui| {
                            let shown = if content.trim().is_empty() {
                                "Sin contenido."
                            } else {
                                content
                            };
                            ui.add(
                                Label::new(
                                    RichText::new(shown)
                                        .font(FontId::new(tipo::CUERPO, FontFamily::Proportional))
                                        .color(p.text),
                                )
                                .wrap()
                                .selectable(true),
                            );
                        });
                });
        });
}

fn render_action_bar(
    ui: &mut egui::Ui,
    ctx: &egui::Context,
    p: Palette,
    detail: &HistoryDetail,
    has_text: bool,
    confirm_delete_id: &mut Option<i64>,
    copied_until: &mut Option<Instant>,
) -> Option<DetailAction> {
    let mut action = None;
    let copied_active = copied_until.is_some_and(|deadline| Instant::now() < deadline);
    if copied_until.is_some() && !copied_active {
        *copied_until = None;
    }

    ui.horizontal_wrapped(|ui| {
        ui.spacing_mut().item_spacing = Vec2::new(espacio::XS, espacio::XS);

        let copy_label = if copied_active { "Copiado" } else { "Copiar" };
        let copy_btn = small_button(
            copy_label,
            if copied_active { p.accent } else { p.text },
            p.surface,
            if copied_active { p.accent } else { p.line },
        );
        if ui.add_enabled(has_text, copy_btn).clicked() {
            ctx.copy_text(detail.transcription.clone());
            *copied_until = Some(Instant::now() + Duration::from_secs(2));
            action = Some(DetailAction::Status {
                message: "Transcripción copiada al portapapeles.".into(),
                is_error: false,
            });
        }

        for format in [
            ExportFormat::Txt,
            ExportFormat::Srt,
            ExportFormat::Vtt,
            ExportFormat::Docx,
        ] {
            let label = format!("Exportar {}", format.label());
            let btn = small_button(&label, p.accent, p.surface, p.line);
            if ui.add_enabled(has_text, btn).clicked() {
                action = Some(DetailAction::Export(format));
            }
        }

        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            if *confirm_delete_id == Some(detail.id) {
                let cancel_btn = small_button("Cancelar", p.muted, p.surface, p.line);
                if ui.add(cancel_btn).clicked() {
                    *confirm_delete_id = None;
                }
                let confirm_btn = small_button("Confirmar borrado", p.danger, p.surface, p.danger);
                if ui.add(confirm_btn).clicked() {
                    *confirm_delete_id = None;
                    action = Some(DetailAction::ConfirmDelete {
                        id: detail.id,
                        file_path: detail.file_path.clone(),
                    });
                }
            } else {
                let del_btn = small_button("Eliminar", p.danger, p.bg, p.line);
                if ui.add(del_btn).clicked() {
                    *confirm_delete_id = Some(detail.id);
                }
            }
        });
    });

    action
}

pub fn delete_confirmation_text(file_name: &str) -> String {
    let label = if file_name.trim().is_empty() {
        "Sin título"
    } else {
        file_name.trim()
    };
    format!(
        "¿Estás seguro de que querés borrar la transcripción de '{label}' del historial?

Esta acción no eliminará tu archivo de audio, solo el registro guardado."
    )
}

pub fn export_payload(detail: &HistoryDetail, format: ExportFormat) -> (String, String, String) {
    (
        TRANSCRIPT_HEADING.to_owned(),
        suggested_filename(&detail.file_name, format),
        detail.transcription.clone(),
    )
}

fn format_meta_line(detail: &HistoryDetail, word_count: usize) -> String {
    let date = if detail.created_at.trim().is_empty() {
        "Fecha desconocida"
    } else {
        detail.created_at.trim()
    };
    let duration = if detail.duration.trim().is_empty() {
        "00:00"
    } else {
        detail.duration.trim()
    };
    let lang = if detail.language.trim().is_empty() {
        "-"
    } else {
        detail.language.trim()
    };
    format!("{date}  ·  Duración {duration}  ·  Idioma {lang}  ·  {word_count} palabras")
}

fn small_button(label: &str, fg: egui::Color32, bg: egui::Color32, border: egui::Color32) -> Button<'static> {
    Button::new(
        RichText::new(label.to_owned())
            .font(FontId::new(tipo::ETIQUETA, semibold_family()))
            .color(fg),
    )
    .fill(bg)
    .stroke(Stroke::new(1.0, border))
    .corner_radius(CornerRadius::same(radio::CONTROL))
    .min_size(Vec2::new(68.0, 30.0))
}

fn open_file_in_os(path: &Path) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    let mut cmd = {
        let mut c = Command::new("explorer");
        c.arg(path);
        c
    };
    #[cfg(not(target_os = "windows"))]
    let mut cmd = {
        let mut c = Command::new("xdg-open");
        c.arg(path);
        c
    };
    cmd.spawn()
        .map(|_| ())
        .map_err(|err| format!("No se pudo abrir el audio: {err}"))
}
