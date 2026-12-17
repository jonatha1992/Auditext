//! Barra superior de controles: materia, fuente de audio, estado y acciones.

use eframe::egui::{self, Align, Button, ComboBox, CornerRadius, FontId, Frame, Layout, Margin, RichText, Stroke, Vec2};

use crate::audio::sources::{Source, discover};
use crate::config::ResolverConfig;
use crate::domain::events::AppCommand;
use crate::domain::turn::SessionStatus;
use crate::rag::SubjectRef;
use crate::rag::catalog::default_index_root;

use super::app::ResolverApp;
use super::fonts::{bold_family, semibold_family};
use super::tokens::{espacio, radio, tipo};

impl ResolverApp {
    fn persist_resolver_config(&mut self, update: impl FnOnce(&mut ResolverConfig)) {
        let path = ResolverConfig::path(&default_index_root());
        let mut cfg = ResolverConfig::load(&path).unwrap_or_default();
        update(&mut cfg);
        if let Err(err) = cfg.save(&path) {
            self.state.status_detail = Some(format!("No se pudo guardar la configuración: {err}"));
        }
    }

    fn render_audio_picker(&mut self, ui: &mut egui::Ui, enabled: bool, is_stopped: bool, width: f32) {
        let Some(picker) = self.audio_picker.clone() else { return; };
        let selected = picker.0.lock().expect("selector de audio").selected.clone();
        ui.label("Escuchar desde");
        let mut chosen: Option<Source> = None;
        let mut opened = false;
        ui.add_enabled_ui(enabled, |ui| {
            let popup = ComboBox::from_id_salt("resolver_audio_source")
                .width(width)
                .truncate()
                .selected_text(selected.label())
                .show_ui(ui, |ui| {
                    let available = picker.0.lock().expect("selector de audio").available.clone();
                    for source in available.iter() {
                        let label = match source {
                            Source::Application { pid, .. } => format!("App: {} ({pid})", source.label()),
                            _ => source.label().to_owned(),
                        };
                        if ui.selectable_label(source == &selected, label).clicked() {
                            chosen = Some(source.clone());
                        }
                    }
                });
            opened = popup.response.clicked() && popup.inner.is_some();
        });
        if let Some(source) = chosen {
            if is_stopped {
                picker.0.lock().expect("selector de audio").selected = source.clone();
                self.persist_resolver_config(|cfg| cfg.audio_source = source);
            } else if self.cmd_tx.send(AppCommand::SelectAudioSource(source)).is_err() {
                self.state.status_detail = Some("La sesión de audio ya terminó.".into());
            }
        }
        if opened {
            if is_stopped {
                match discover() {
                    Ok(sources) => picker.0.lock().expect("selector de audio").available = sources.into(),
                    Err(detail) => self.state.status_detail = Some(detail),
                }
            } else if self.cmd_tx.send(AppCommand::RefreshAudioSources).is_err() {
                self.state.status_detail = Some("La sesión de audio ya terminó.".into());
            }
        }
    }

    fn render_subject_picker(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, enabled: bool, is_stopped: bool, width: f32) {
        let p = self.palette;
        let selected = self.state.selected_subject.clone();
        let title = selected.as_ref().map_or("Sin materia", |subject| subject.title.as_str());
        ui.label("Materia");
        let mut chosen: Option<SubjectRef> = None;
        ui.add_enabled_ui(enabled && !self.state.subjects.is_empty(), |ui| {
            ComboBox::from_id_salt("resolver_subject")
                .width(width)
                .truncate()
                .selected_text(title)
                .show_ui(ui, |ui| {
                    for subject in &self.state.subjects {
                        let current = selected.as_ref() == Some(subject);
                        if ui.selectable_label(current, &subject.title).clicked() && !current {
                            chosen = Some(subject.clone());
                        }
                    }
                });
        });
        if let Some(subject) = chosen {
            if is_stopped {
                let id = subject.id.clone();
                self.state.selected_subject = Some(subject);
                self.persist_resolver_config(|cfg| cfg.subject_id = Some(id));
            } else if self.cmd_tx.send(AppCommand::SelectSubject(subject.id)).is_err() {
                self.state.status_detail = Some("No se pudo cambiar la materia: la sesión ya terminó.".into());
            }
        }
        let import_btn = Button::new(
            RichText::new("Importar")
                .font(FontId::new(tipo::CHICO, semibold_family()))
                .color(p.text),
        )
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .min_size(Vec2::new(68.0, 26.0));
        if ui.add(import_btn).on_hover_text("Importar cuaderno desde NotebookLM").clicked() {
            self.notebook_import.open(ctx);
        }
    }

    fn render_header_actions(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, status: SessionStatus, can_stop: bool, can_pause: bool) {
        let p = self.palette;
        let is_stopped = matches!(status, SessionStatus::Stopped | SessionStatus::Unavailable);
        let capture_busy = self.is_capture_busy();
        let has_turns = self.state.history_position().1 > 0;
        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            ui.spacing_mut().item_spacing.x = espacio::S;
            let button = |text, color, fill, border, min_w| {
                Button::new(RichText::new(text).font(FontId::new(tipo::ETIQUETA, semibold_family())).color(color))
                    .fill(fill)
                    .stroke(border)
                    .corner_radius(CornerRadius::same(radio::CONTROL))
                    .min_size(Vec2::new(min_w, 28.0))
            };
            if is_stopped {
                let start_btn = button("Iniciar", p.on_accent, p.accent, Stroke::NONE, 82.0);
                let resp = ui.add_enabled(!capture_busy, start_btn);
                if capture_busy {
                    resp.on_disabled_hover_text("Detené En vivo o Entrevista antes de iniciar Resolver.");
                } else if resp.clicked() {
                    self.start_resolver_session(ctx);
                }
            } else {
                if ui.add_enabled(can_stop, button("Detener", p.danger, p.surface, Stroke::new(1.0, p.danger), 82.0)).clicked() {
                    self.stop_resolver_session();
                }
                let pause = if status == SessionStatus::Paused { "Reanudar" } else { "Pausar" };
                if ui.add_enabled(can_pause, button(pause, p.text, p.surface, Stroke::new(1.0, p.line), 82.0)).clicked() {
                    if self.cmd_tx.send(AppCommand::TogglePause).is_ok() {
                        self.state.toggle_pause();
                    } else {
                        self.state.status_detail = Some("La sesión de audio ya terminó.".into());
                    }
                }
            }
            let save_btn = button("Guardar", p.text, p.surface, Stroke::new(1.0, p.line), 74.0);
            if ui.add_enabled(has_turns && status != SessionStatus::Streaming, save_btn)
                .on_hover_text("Guardar preguntas y respuestas en Historial y TXT")
                .clicked()
            {
                self.save_resolver_session();
            }
        });
    }

    pub(super) fn render_header(&mut self, ctx: &egui::Context) {
        let p = self.palette;
        let content_w = ctx.available_rect().width();
        let pad_x = if content_w < 1100.0 { espacio::L } else { espacio::XL } as i8;
        let has_picker = self.audio_picker.is_some();
        let two_rows = if has_picker { content_w < 1120.0 } else { content_w < 860.0 };
        let header_h = if two_rows { 76.0 } else { 46.0 };
        let status = self.state.status;
        let is_stopped = matches!(status, SessionStatus::Stopped | SessionStatus::Unavailable);
        let can_stop = !is_stopped;
        let can_pause = matches!(status, SessionStatus::Listening | SessionStatus::Streaming | SessionStatus::Paused);
        let can_pick = status != SessionStatus::Starting;
        let dot = match status {
            SessionStatus::Listening => p.accent,
            SessionStatus::Starting | SessionStatus::Streaming | SessionStatus::Paused => p.warn,
            SessionStatus::Stopped | SessionStatus::Unavailable => p.danger,
        };

        egui::TopBottomPanel::top("resolver_header")
            .exact_height(header_h)
            .show_separator_line(false)
            .frame(Frame::new().fill(p.bg).inner_margin(Margin::symmetric(pad_x, if two_rows { 5 } else { 7 })))
            .show(ctx, |ui| {
                if two_rows {
                    ui.vertical(|ui| {
                        ui.spacing_mut().item_spacing.y = 6.0;
                        let row_w = ui.available_width();
                        ui.allocate_ui(Vec2::new(row_w, 28.0), |ui| {
                            ui.horizontal_centered(|ui| {
                                ui.label(RichText::new("Resolver preguntas")
                                    .font(FontId::new(tipo::TITULO, bold_family())).color(p.text));
                                ui.add_space(espacio::S);
                                let (rect, _) = ui.allocate_exact_size(Vec2::splat(8.0), egui::Sense::hover());
                                ui.painter().circle_filled(rect.center(), 4.0, dot);
                                ui.label(RichText::new(status.label()).size(12.5).color(p.muted));
                                self.render_header_actions(ui, ctx, status, can_stop, can_pause);
                            });
                        });
                        ui.allocate_ui(Vec2::new(row_w, 26.0), |ui| {
                            ui.horizontal_centered(|ui| {
                                let subj_w = if has_picker { ((row_w - 180.0) * 0.52).clamp(130.0, 220.0) } else { 220.0 };
                                let audio_w = ((row_w - 180.0) * 0.42).clamp(115.0, 170.0);
                                self.render_subject_picker(ui, ctx, can_pick, is_stopped, subj_w);
                                if has_picker {
                                    ui.add_space(espacio::S);
                                    self.render_audio_picker(ui, can_pick, is_stopped, audio_w);
                                }
                            });
                        });
                    });
                } else {
                    ui.horizontal_centered(|ui| {
                        ui.label(RichText::new("Resolver preguntas")
                            .font(FontId::new(tipo::TITULO, bold_family())).color(p.text));
                        ui.add_space(espacio::M);
                        let (rect, _) = ui.allocate_exact_size(Vec2::splat(8.0), egui::Sense::hover());
                        ui.painter().circle_filled(rect.center(), 4.0, dot);
                        ui.label(RichText::new(status.label()).size(12.5).color(p.muted));
                        ui.add_space(espacio::M);
                        self.render_subject_picker(ui, ctx, can_pick, is_stopped, 175.0);
                        if has_picker {
                            ui.add_space(espacio::S);
                            self.render_audio_picker(ui, can_pick, is_stopped, 142.0);
                        }
                        self.render_header_actions(ui, ctx, status, can_stop, can_pause);
                    });
                }
            });

        let rect = ctx.available_rect();
        ctx.layer_painter(egui::LayerId::new(egui::Order::Middle, egui::Id::new("header_divider")))
            .hline(rect.x_range(), rect.top(), Stroke::new(1.0, p.line));

        if let Some(detail) = &self.state.status_detail {
            let dismiss = egui::TopBottomPanel::top("resolver_notice")
                .frame(Frame::new().fill(p.surface).inner_margin(Margin::symmetric(pad_x, 7)))
                .show(ctx, |ui| {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        let dismiss = ui.button("Descartar").clicked();
                        ui.with_layout(Layout::left_to_right(Align::Center), |ui| {
                            ui.add(egui::Label::new(RichText::new(detail).color(p.warn)).wrap());
                        });
                        dismiss
                    }).inner
                }).inner;
            if dismiss {
                self.state.dismiss_notice();
            }
        }
    }
}
