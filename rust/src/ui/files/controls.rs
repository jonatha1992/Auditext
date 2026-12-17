use eframe::egui::{self, Align, Button, ComboBox, CornerRadius, FontId, Frame, Layout, Margin, ProgressBar, RichText, Stroke, Vec2};

use crate::ui::fonts::semibold_family;
use crate::ui::tokens::{Palette, espacio, radio, tipo};

use super::{FilesScreenState, InputLanguage};

pub(super) fn render_bottom_bar(
    ctx: &egui::Context,
    p: Palette,
    state: &mut FilesScreenState,
    pad_x: i8,
) {
    egui::TopBottomPanel::bottom("files_controls_bar")
        .show_separator_line(false)
        .frame(
            Frame::new()
                .fill(p.surface)
                .stroke(Stroke::new(1.0, p.line))
                .inner_margin(Margin::symmetric(pad_x, 10)),
        )
        .show(ctx, |ui| {
            if state.running {
                ui.horizontal(|ui| {
                    ui.label(
                        RichText::new(&state.progress_label)
                            .size(tipo::ETIQUETA)
                            .color(p.muted),
                    );
                });
                ui.add_space(4.0);
                ui.add(
                    ProgressBar::new(state.progress.clamp(0.0, 1.0))
                        .desired_height(6.0)
                        .fill(p.accent),
                );
                ui.add_space(espacio::S);
            }

            ui.horizontal(|ui| {
                ui.spacing_mut().item_spacing.x = espacio::M;
                ui.label(RichText::new("Idioma:").size(tipo::ETIQUETA).color(p.muted));
                ui.add_enabled_ui(!state.running, |ui| {
                    ComboBox::from_id_salt("files_lang_combo")
                        .selected_text(state.language.label())
                        .width(150.0)
                        .show_ui(ui, |ui| {
                            for lang in InputLanguage::ALL {
                                ui.selectable_value(&mut state.language, lang, lang.label());
                            }
                        });
                    ui.checkbox(&mut state.timestamps, "Marcas de tiempo");
                    ui.checkbox(&mut state.use_vad, "Saltear silencios (VAD)");
                });

                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if state.running {
                        let cancel = Button::new(
                            RichText::new("Cancelar")
                                .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                                .color(p.danger),
                        )
                        .fill(p.sunken)
                        .stroke(Stroke::new(1.0, p.danger))
                        .corner_radius(CornerRadius::same(radio::CONTROL))
                        .min_size(Vec2::new(124.0, 32.0));
                        if ui.add(cancel).clicked() {
                            state.cancel_transcription();
                        }
                    } else {
                        let can_start = !state.queue.is_empty();
                        let primary = Button::new(
                            RichText::new("Transcribir")
                                .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                                .color(p.on_accent),
                        )
                        .fill(p.accent)
                        .stroke(Stroke::NONE)
                        .corner_radius(CornerRadius::same(radio::CONTROL))
                        .min_size(Vec2::new(132.0, 32.0));
                        if ui.add_enabled(can_start, primary).clicked() {
                            state.start_transcription(ctx);
                        }
                    }
                });
            });
        });
}
