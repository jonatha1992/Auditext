//! Columna izquierda de Historial: búsqueda, lista paginada de tarjetas y controles de página.

use eframe::egui::{
    self, Align, Button, CornerRadius, FontFamily, FontId, Frame, Label, Layout, Margin, RichText,
    ScrollArea, Sense, Stroke, TextEdit, Vec2,
};

use crate::ui::fonts::{bold_family, semibold_family};
use crate::ui::tokens::{Palette, espacio, radio, tipo};

use super::store::{HistoryPage, HistorySummary};

pub enum ListAction {
    None,
    SearchChanged,
    SearchSubmit,
    ClearSearch,
    Select(i64),
    GoPage(usize),
}

pub fn render_list_column(
    ui: &mut egui::Ui,
    p: Palette,
    search_input: &mut String,
    page_data: &HistoryPage,
    selected_id: Option<i64>,
    loading: bool,
) -> ListAction {
    let mut action = ListAction::None;

    ui.label(
        RichText::new("TRANSCRIPCIONES GUARDADAS")
            .font(FontId::new(10.5, bold_family()))
            .color(p.accent),
    );
    ui.add_space(espacio::XS);

    ui.horizontal(|ui| {
        let clear_w = if search_input.is_empty() { 0.0 } else { 58.0 };
        let edit_w = (ui.available_width() - clear_w - if clear_w > 0.0 { 4.0 } else { 0.0 }).max(120.0);
        let resp = ui.add_sized(
            Vec2::new(edit_w, 30.0),
            TextEdit::singleline(search_input)
                .hint_text("Buscar...")
                .font(FontId::new(tipo::ETIQUETA, FontFamily::Proportional)),
        );
        if resp.changed() {
            action = ListAction::SearchChanged;
        }
        if resp.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter)) {
            action = ListAction::SearchSubmit;
        }
        if !search_input.is_empty() {
            let clear = Button::new(
                RichText::new("Limpiar")
                    .font(FontId::new(tipo::CHICO, FontFamily::Proportional))
                    .color(p.muted),
            )
            .fill(p.surface)
            .stroke(Stroke::new(1.0, p.line))
            .corner_radius(CornerRadius::same(radio::CONTROL))
            .min_size(Vec2::new(56.0, 30.0));
            if ui.add(clear).clicked() {
                search_input.clear();
                action = ListAction::ClearSearch;
            }
        }
    });

    ui.add_space(espacio::S);

    let list_h = (ui.available_height() - 42.0).max(120.0);
    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::PANEL))
        .inner_margin(Margin::same(6))
        .show(ui, |ui| {
            ui.set_min_size(Vec2::new(ui.available_width(), list_h));
            ui.set_max_size(Vec2::new(ui.available_width(), list_h));
            ScrollArea::vertical()
                .id_salt("history_cards_scroll")
                .auto_shrink([false, false])
                .show(ui, |ui| {
                    if page_data.items.is_empty() {
                        let empty_msg = if loading {
                            "Cargando historial..."
                        } else if page_data.query.is_empty() {
                            "No hay transcripciones guardadas."
                        } else {
                            "Sin coincidencias para la búsqueda."
                        };
                        ui.add_space(espacio::L);
                        ui.label(
                            RichText::new(empty_msg)
                                .font(FontId::new(tipo::ETIQUETA, FontFamily::Proportional))
                                .color(p.muted),
                        );
                    } else {
                        for item in &page_data.items {
                            if render_history_card(ui, p, item, selected_id == Some(item.id)) {
                                action = ListAction::Select(item.id);
                            }
                            ui.add_space(espacio::XS);
                        }
                    }
                });
        });

    ui.add_space(espacio::S);
    if let Some(target_page) = render_pagination(ui, p, page_data, loading) {
        action = ListAction::GoPage(target_page);
    }

    action
}

fn render_pagination(
    ui: &mut egui::Ui,
    p: Palette,
    page_data: &HistoryPage,
    loading: bool,
) -> Option<usize> {
    let mut next_page = None;
    let cur = page_data.page;
    let total_pages = page_data.total_pages();
    ui.horizontal(|ui| {
        let prev = Button::new(
            RichText::new("Anterior")
                .font(FontId::new(tipo::CHICO, semibold_family()))
                .color(if cur > 0 { p.text } else { p.faint }),
        )
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .min_size(Vec2::new(66.0, 26.0));
        if ui.add_enabled(cur > 0 && !loading, prev).clicked() {
            next_page = Some(cur - 1);
        }

        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            let has_next = cur + 1 < total_pages;
            let next = Button::new(
                RichText::new("Siguiente")
                    .font(FontId::new(tipo::CHICO, semibold_family()))
                    .color(if has_next { p.text } else { p.faint }),
            )
            .fill(p.surface)
            .stroke(Stroke::new(1.0, p.line))
            .corner_radius(CornerRadius::same(radio::CONTROL))
            .min_size(Vec2::new(68.0, 26.0));
            if ui.add_enabled(has_next && !loading, next).clicked() {
                next_page = Some(cur + 1);
            }
            ui.centered_and_justified(|ui| {
                ui.label(
                    RichText::new(format!("Pág. {} / {}", cur + 1, total_pages))
                        .font(FontId::new(tipo::CHICO, FontFamily::Proportional))
                        .color(p.muted),
                );
            });
        });
    });
    next_page
}

fn render_history_card(
    ui: &mut egui::Ui,
    p: Palette,
    item: &HistorySummary,
    selected: bool,
) -> bool {
    let fill = if selected { p.sel } else { p.bg };
    let stroke = Stroke::new(1.0, if selected { p.accent } else { p.line });
    let response = Frame::new()
        .fill(fill)
        .stroke(stroke)
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .inner_margin(Margin::symmetric(10, 7))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            let title = if item.file_name.trim().is_empty() {
                "Sin título"
            } else {
                item.file_name.trim()
            };
            let short_title: String = if title.chars().count() > 54 {
                let cut: String = title.chars().take(53).collect();
                format!("{cut}…")
            } else {
                title.to_owned()
            };
            ui.add(
                Label::new(
                    RichText::new(short_title)
                        .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                        .color(p.text),
                )
                .wrap()
                .selectable(false),
            );
            let mut meta = format!("{}  ·  {}", item.created_at, item.duration);
            if item.has_summary {
                meta.push_str("  ·  Resumen");
            }
            ui.label(
                RichText::new(meta)
                    .font(FontId::new(10.5, FontFamily::Proportional))
                    .color(p.muted),
            );
        })
        .response
        .interact(Sense::click());
    response.clicked()
}
