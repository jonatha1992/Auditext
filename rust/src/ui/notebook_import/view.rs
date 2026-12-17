//! Renderizado egui del diálogo de importación desde NotebookLM.

use std::sync::atomic::Ordering;

use eframe::egui::{
    self, Align, Button, ComboBox, CornerRadius, FontId, Frame, Layout, Margin, ProgressBar,
    RichText, Stroke, TextEdit, Vec2,
};

use crate::notebook_import::{NotebookRef, ProfileRef};

use crate::ui::fonts::{bold_family, semibold_family};
use crate::ui::tokens::{Palette, espacio, radio, tipo};

use super::{NOTEBOOK_PLACEHOLDER, NotebookImportDialog, PROFILE_PLACEHOLDER, StatusTone};

impl NotebookImportDialog {
    pub fn render(&mut self, ctx: &egui::Context, p: Palette) {
        if !self.open {
            return;
        }
        let mut window_open = self.open;
        let mut action_load_profiles = false;
        let mut action_load_notebooks: Option<String> = None;
        let mut picked_notebook: Option<usize> = None;
        let mut action_start_import = false;
        let mut action_cancel = false;
        let mut action_close = false;
        if ctx.input(|i| i.key_pressed(egui::Key::Escape)) {
            action_close = true;
        }

        egui::Window::new("Importar desde NotebookLM")
            .collapsible(false)
            .resizable(false)
            .default_width(480.0)
            .min_width(440.0)
            .max_width(500.0)
            .anchor(egui::Align2::CENTER_CENTER, Vec2::ZERO)
            .frame(
                Frame::new()
                    .fill(p.surface)
                    .stroke(Stroke::new(1.0, p.line))
                    .corner_radius(CornerRadius::same(radio::CONTROL))
                    .inner_margin(Margin::same(espacio::L as i8)),
            )
            .open(&mut window_open)
            .show(ctx, |ui| {
                ui.spacing_mut().item_spacing.y = espacio::S;
                ui.label(
                    RichText::new(
                        "Descargá las fuentes de un cuaderno al índice local FTS5 para usarlo sin conexión.",
                    )
                    .size(tipo::ETIQUETA)
                    .color(p.muted),
                );

                ui.horizontal(|ui| {
                    ui.label(
                        RichText::new("Cuenta")
                            .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                            .color(p.muted),
                    );
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        let reload_btn = Button::new(
                            RichText::new("Actualizar cuentas")
                                .font(FontId::new(tipo::CHICO, semibold_family()))
                                .color(p.text),
                        )
                        .fill(p.bg)
                        .stroke(Stroke::new(1.0, p.line))
                        .corner_radius(CornerRadius::same(radio::CONTROL));
                        if ui.add_enabled(!self.busy, reload_btn).clicked() {
                            action_load_profiles = true;
                        }
                    });
                });

                let selected_profile_label = self
                    .selected_profile
                    .and_then(|i| self.profiles.get(i))
                    .map(ProfileRef::label)
                    .unwrap_or_else(|| PROFILE_PLACEHOLDER.into());
                ui.add_enabled_ui(!self.busy && !self.profiles.is_empty(), |ui| {
                    ComboBox::from_id_salt("nlm_import_profile")
                        .width(ui.available_width())
                        .selected_text(selected_profile_label)
                        .show_ui(ui, |ui| {
                            for (idx, prof) in self.profiles.iter().enumerate() {
                                let active = self.selected_profile == Some(idx);
                                if ui.selectable_label(active, prof.label()).clicked() && !active {
                                    self.selected_profile = Some(idx);
                                    action_load_notebooks = Some(prof.name.clone());
                                }
                            }
                        });
                });

                ui.label(
                    RichText::new("Cuaderno")
                        .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                        .color(p.muted),
                );
                let selected_nb_label = self
                    .selected_notebook
                    .and_then(|i| self.notebooks.get(i))
                    .map(NotebookRef::label)
                    .unwrap_or_else(|| NOTEBOOK_PLACEHOLDER.into());
                ui.add_enabled_ui(!self.busy && !self.notebooks.is_empty(), |ui| {
                    ComboBox::from_id_salt("nlm_import_notebook")
                        .width(ui.available_width())
                        .selected_text(selected_nb_label)
                        .show_ui(ui, |ui| {
                            for (idx, nb) in self.notebooks.iter().enumerate() {
                                let active = self.selected_notebook == Some(idx);
                                if ui.selectable_label(active, nb.label()).clicked() {
                                    picked_notebook = Some(idx);
                                }
                            }
                        });
                });

                ui.label(
                    RichText::new("Nombre de la materia")
                        .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                        .color(p.muted),
                );
                ui.add_enabled(
                    !self.busy && self.selected_notebook.is_some(),
                    TextEdit::singleline(&mut self.subject_name)
                        .desired_width(f32::INFINITY)
                        .hint_text("Nombre visible en Resolver"),
                );

                ui.add_enabled(
                    !self.busy,
                    egui::Checkbox::new(
                        &mut self.refresh,
                        "Volver a descargar fuentes aunque no hayan cambiado",
                    ),
                );

                if self.busy {
                    let fraction = if self.progress_total > 0 {
                        (self.progress_current as f32 / self.progress_total as f32).clamp(0.0, 1.0)
                    } else {
                        0.0
                    };
                    let bar_text = if self.stage.is_empty() {
                        "Trabajando…".to_string()
                    } else {
                        self.stage.clone()
                    };
                    ui.add(
                        ProgressBar::new(fraction)
                            .text(bar_text)
                            .desired_width(ui.available_width()),
                    );
                }

                let status_color = match self.status_tone {
                    StatusTone::Muted => p.muted,
                    StatusTone::Ok => p.ok,
                    StatusTone::Warn => p.warn,
                    StatusTone::Danger => p.danger,
                };
                ui.add(
                    egui::Label::new(RichText::new(&self.status).size(tipo::ETIQUETA).color(status_color))
                        .wrap(),
                );

                ui.add_space(espacio::XS);
                ui.horizontal(|ui| {
                    let can_import = !self.busy
                        && self.catalog_profile.is_some()
                        && self.selected_notebook.is_some()
                        && !self.subject_name.trim().is_empty();
                    let import_btn = Button::new(
                        RichText::new("Importar")
                            .font(FontId::new(tipo::ETIQUETA, bold_family()))
                            .color(p.on_accent),
                    )
                    .fill(p.accent)
                    .stroke(Stroke::NONE)
                    .corner_radius(CornerRadius::same(radio::CONTROL))
                    .min_size(Vec2::new(104.0, 30.0));
                    if ui.add_enabled(can_import, import_btn).clicked() {
                        action_start_import = true;
                    }

                    if self.busy {
                        let cancel_btn = Button::new(
                            RichText::new("Cancelar")
                                .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                                .color(p.danger),
                        )
                        .fill(p.bg)
                        .stroke(Stroke::new(1.0, p.danger))
                        .corner_radius(CornerRadius::same(radio::CONTROL))
                        .min_size(Vec2::new(92.0, 30.0));
                        if ui.add(cancel_btn).clicked() {
                            action_cancel = true;
                        }
                    }

                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        let close_btn = Button::new(
                            RichText::new("Cerrar")
                                .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                                .color(p.text),
                        )
                        .fill(p.bg)
                        .stroke(Stroke::new(1.0, p.line))
                        .corner_radius(CornerRadius::same(radio::CONTROL))
                        .min_size(Vec2::new(82.0, 30.0));
                        if ui.add(close_btn).clicked() {
                            action_close = true;
                        }
                    });
                });
            });

        if !window_open || action_close {
            self.close();
            return;
        }
        if let Some(idx) = picked_notebook {
            self.select_notebook(idx);
        }
        if action_cancel {
            self.cancel.store(true, Ordering::Relaxed);
            self.set_status("Cancelando operación…", StatusTone::Warn);
        }
        if action_load_profiles {
            self.load_profiles(ctx);
        } else if let Some(profile) = action_load_notebooks {
            self.load_notebooks(ctx, profile);
        } else if action_start_import {
            self.start_import(ctx);
        }
    }
}
