//! Paneles de pregunta, respuesta, transcripción e historial de turnos.

use std::time::{Duration, Instant};

use eframe::egui::{
    self, Align, Button, Color32, CornerRadius, FontFamily, FontId, Frame, Label, Layout, Margin,
    Pos2, Rect, RichText, ScrollArea, Sense, Stroke, UiBuilder, Vec2,
};

use super::app::ResolverApp;
use super::fonts::{bold_family, semibold_family};
use super::rich_text::{build_answer_layout_job, strip_bold_markers};
use super::tokens::{espacio, radio, tipo};

impl ResolverApp {
    pub(super) fn render_question_card(&self, ui: &mut egui::Ui) {
        let p = self.palette;
        Frame::new()
            .fill(p.surface)
            .stroke(Stroke::new(1.0, p.line))
            .corner_radius(CornerRadius::same(radio::PANEL))
            .inner_margin(Margin::symmetric(16, 9))
            .show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.label(
                    RichText::new("PREGUNTA DETECTADA")
                        .font(FontId::new(10.5, bold_family()))
                        .color(p.warn),
                );
                ui.add_space(2.0);
                let question = &self.state.displayed_turn().question;
                let text = if question.is_empty() {
                    "Esperando una pregunta…"
                } else {
                    question
                };
                ScrollArea::vertical()
                    .id_salt("pregunta_scroll")
                    .max_height(80.0)
                    .show(ui, |ui| {
                        ui.add(
                            Label::new(
                                RichText::new(text)
                                    .font(FontId::new(tipo::PREGUNTA, semibold_family()))
                                    .color(p.text),
                            )
                            .wrap(),
                        );
                    });
            });
    }

    pub(super) fn render_main_column(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        let p = self.palette;
        let copied_active = self
            .copied_until
            .is_some_and(|deadline| Instant::now() < deadline);
        if self.copied_until.is_some() && !copied_active {
            self.copied_until = None;
        }

        Frame::new()
            .fill(p.surface)
            .stroke(Stroke::new(1.0, p.line))
            .corner_radius(CornerRadius::same(radio::PANEL))
            .inner_margin(Margin::symmetric(20, 14))
            .show(ui, |ui| {
                let inner = Vec2::new(
                    ui.available_width().max(0.0),
                    ui.available_height().max(0.0),
                );
                ui.set_min_size(inner);
                ui.set_max_size(inner);

                ui.horizontal(|ui| {
                    ui.label(
                        RichText::new("PARA DECIR")
                            .font(FontId::new(tipo::ETIQUETA, bold_family()))
                            .color(p.accent),
                    );
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        ui.spacing_mut().item_spacing.x = espacio::S;

                        let answer = &self.state.displayed_turn().answer;
                        let has_answer = !answer.trim().is_empty();
                        let speaking = self.state.speaking;
                        let speech_label = if speaking { "Detener voz" } else { "Escuchar" };
                        let speak_btn = Button::new(
                            RichText::new(speech_label)
                                .font(FontId::new(tipo::ETIQUETA, FontFamily::Proportional))
                                .color(p.text),
                        )
                        .fill(p.bg)
                        .stroke(Stroke::new(1.0, p.line))
                        .corner_radius(CornerRadius::same(radio::CONTROL))
                        .min_size(Vec2::new(78.0, 28.0));
                        if ui.add_enabled(speaking || has_answer, speak_btn).clicked() {
                            if speaking {
                                self.tts.stop();
                            } else {
                                self.tts.speak(strip_bold_markers(answer));
                            }
                        }

                        let copy_label = if copied_active { "Copiado" } else { "Copiar" };
                        let copy_text_color = if copied_active { p.accent } else { p.text };
                        let copy_btn = Button::new(
                            RichText::new(copy_label)
                                .font(FontId::new(tipo::ETIQUETA, FontFamily::Proportional))
                                .color(copy_text_color),
                        )
                        .fill(p.bg)
                        .stroke(Stroke::new(
                            1.0,
                            if copied_active { p.accent } else { p.line },
                        ))
                        .corner_radius(CornerRadius::same(radio::CONTROL))
                        .min_size(Vec2::new(74.0, 28.0));

                        if ui.add_enabled(has_answer, copy_btn).clicked() {
                            ctx.copy_text(strip_bold_markers(answer));
                            self.copied_until = Some(Instant::now() + Duration::from_millis(1500));
                            ctx.request_repaint_after(Duration::from_millis(1520));
                        }
                    });
                });

                ui.add_space(espacio::S);

                let scroll_h = ui.available_height();
                let wrap_w = ui.available_width() - 14.0;
                let answer = &self.state.displayed_turn().answer;

                ScrollArea::vertical()
                    .id_salt("para_decir_scroll")
                    .auto_shrink([false, false])
                    .max_height(scroll_h)
                    .stick_to_bottom(false)
                    .show(ui, |ui| {
                        if answer.is_empty() {
                            ui.label(
                                RichText::new("Aparecerá cuando detectemos una pregunta")
                                    .font(FontId::new(tipo::DISPLAY, semibold_family()))
                                    .color(p.muted),
                            );
                        } else {
                            let job = build_answer_layout_job(
                                answer,
                                tipo::DISPLAY,
                                p.text,
                                Color32::WHITE,
                                wrap_w,
                            );
                            ui.add(Label::new(job).selectable(true));
                        }
                    });
            });
    }

    pub(super) fn render_side_column(&mut self, ui: &mut egui::Ui) {
        let p = self.palette;
        let outer = ui.available_size();
        let compact = outer.y < 320.0;
        let pad = if compact || outer.x < 260.0 { 12 } else { 16 };
        let sec_gap = if compact { espacio::XS } else { espacio::S };
        Frame::new()
            .fill(p.sunken)
            .stroke(Stroke::new(1.0, p.line))
            .corner_radius(CornerRadius::same(radio::PANEL))
            .inner_margin(Margin::same(pad))
            .show(ui, |ui| {
                let inner = Vec2::new(
                    ui.available_width().max(0.0),
                    ui.available_height().max(0.0),
                );
                let (panel_rect, _) = ui.allocate_exact_size(inner, Sense::hover());
                let hist_stacked = inner.x < 252.0;
                let hist_h = if hist_stacked { 44.0 } else { 22.0 };
                let heard_box_h = if compact { 26.0 } else { 38.0 };
                let heard_section_h = 14.0 + espacio::XS + heard_box_h;

                let hist_top = (panel_rect.bottom() - hist_h).max(panel_rect.top());
                let hist_rect = Rect::from_min_max(
                    Pos2::new(panel_rect.left(), hist_top),
                    panel_rect.right_bottom(),
                );
                let div2_y = (hist_top - sec_gap - 1.0).max(panel_rect.top());
                let heard_bottom = (div2_y - sec_gap).max(panel_rect.top());
                let heard_top = (heard_bottom - heard_section_h).max(panel_rect.top());
                let heard_rect = Rect::from_min_max(
                    Pos2::new(panel_rect.left(), heard_top),
                    Pos2::new(panel_rect.right(), heard_bottom),
                );
                let div1_y = (heard_top - sec_gap - 1.0).max(panel_rect.top());
                let top_bottom = (div1_y - sec_gap).max(panel_rect.top());
                let top_rect = Rect::from_min_max(
                    panel_rect.left_top(),
                    Pos2::new(panel_rect.right(), top_bottom),
                );

                let mut top_ui = child_top_down(ui, top_rect);
                if pad < 16 {
                    top_ui.add_space(4.0);
                }
                self.render_ideas_and_details(&mut top_ui, sec_gap);

                if div1_y > panel_rect.top() {
                    paint_divider(ui, panel_rect.left(), panel_rect.right(), div1_y, p.line);
                }
                if heard_rect.height() > 16.0 {
                    let mut heard_ui = child_top_down(ui, heard_rect);
                    self.render_heard_section(&mut heard_ui, compact);
                }
                if div2_y > panel_rect.top() {
                    paint_divider(ui, panel_rect.left(), panel_rect.right(), div2_y, p.line);
                }
                let mut hist_ui = child_top_down(ui, hist_rect);
                self.render_history_bar(&mut hist_ui, hist_stacked);
            });
    }

    fn render_ideas_and_details(&self, ui: &mut egui::Ui, sec_gap: f32) {
        let p = self.palette;
        let turn = self.state.displayed_turn();
        let has_details = !turn.details.trim().is_empty();

        ui.label(
            RichText::new("IDEAS CLAVE")
                .font(FontId::new(11.0, bold_family()))
                .color(p.warn),
        );
        ui.add_space(espacio::XS);

        let avail_h = ui.available_height().max(0.0);
        let ideas_max_h = if has_details {
            let details_reserve = (avail_h * 0.42).max(72.0).min(avail_h * 0.6);
            (avail_h - details_reserve).max(36.0)
        } else {
            avail_h
        };

        ScrollArea::vertical()
            .id_salt("ideas_scroll")
            .auto_shrink([false, true])
            .max_height(ideas_max_h)
            .min_scrolled_height(0.0)
            .show(ui, |ui| {
                let font = FontId::new(13.0, FontFamily::Proportional);
                if turn.ideas.is_empty() {
                    ui.add(Label::new(RichText::new("Se extraerán del tema y de la respuesta.").font(font).color(p.muted)).wrap());
                } else {
                    for idea in &turn.ideas {
                        ui.add(Label::new(RichText::new(format!("• {idea}")).font(font.clone()).color(p.text)).wrap());
                    }
                }
            });

        if !has_details {
            return;
        }

        ui.add_space(sec_gap);
        draw_horizontal_divider(ui, p.line);
        ui.add_space(sec_gap);

        ui.label(
            RichText::new("DETALLES Y EJEMPLOS")
                .font(FontId::new(11.0, bold_family()))
                .color(p.muted),
        );
        ui.add_space(espacio::XS);

        let details_h = ui.available_height().max(0.0);
        ScrollArea::vertical()
            .id_salt("detalles_scroll")
            .auto_shrink([false, true])
            .max_height(details_h)
            .min_scrolled_height(0.0)
            .show(ui, |ui| {
                ui.add(
                    Label::new(
                        RichText::new(&turn.details)
                            .font(FontId::new(tipo::CUERPO, FontFamily::Proportional))
                            .color(p.text),
                    )
                    .wrap()
                    .selectable(true),
                );
            });
    }

    fn render_heard_section(&self, ui: &mut egui::Ui, compact: bool) {
        let p = self.palette;
        ui.label(
            RichText::new("PREGUNTA ESCUCHADA")
                .font(FontId::new(10.5, bold_family()))
                .color(p.faint),
        );
        ui.add_space(espacio::XS);
        Frame::new()
            .fill(p.bg)
            .stroke(Stroke::new(1.0, p.line))
            .corner_radius(CornerRadius::same(radio::CONTROL))
            .inner_margin(Margin::symmetric(10, if compact { 4 } else { 5 }))
            .show(ui, |ui| {
                ui.set_width(ui.available_width());
                let scroll_h = ui.available_height().max(0.0);
                ScrollArea::vertical()
                    .id_salt("heard_scroll")
                    .auto_shrink([false, true])
                    .max_height(scroll_h)
                    .min_scrolled_height(0.0)
                    .show(ui, |ui| {
                        let heard = self.state.displayed_heard();
                        let heard_text = if heard.is_empty() {
                            "Esperando audio…"
                        } else {
                            heard
                        };
                        ui.add(
                            Label::new(
                                RichText::new(heard_text)
                                    .font(FontId::new(tipo::CHICO, FontFamily::Proportional))
                                    .color(p.muted),
                            )
                            .wrap(),
                        );
                    });
            });
    }

    fn render_history_bar(&mut self, ui: &mut egui::Ui, stacked: bool) {
        let p = self.palette;
        let (position, total) = self.state.history_position();
        let mut nav = None;
        if stacked {
            ui.horizontal(|ui| {
                ui.label(
                    RichText::new("HISTORIAL")
                        .font(FontId::new(11.0, bold_family()))
                        .color(p.muted),
                );
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    ui.label(RichText::new(format!("{position}/{total}")).color(p.muted));
                });
            });
            ui.horizontal(|ui| {
                if ui.add_enabled(position > 1, Button::new("Anterior")).clicked() {
                    nav = Some(position - 1);
                }
                if ui.add_enabled(position < total, Button::new("Siguiente")).clicked() {
                    nav = Some(position + 1);
                }
            });
        } else {
            ui.horizontal(|ui| {
                ui.label(
                    RichText::new("HISTORIAL")
                        .font(FontId::new(11.0, bold_family()))
                        .color(p.muted),
                );
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if ui.add_enabled(position < total, Button::new("Siguiente")).clicked() {
                        nav = Some(position + 1);
                    }
                    ui.label(RichText::new(format!("{position}/{total}")).color(p.muted));
                    if ui.add_enabled(position > 1, Button::new("Anterior")).clicked() {
                        nav = Some(position - 1);
                    }
                });
            });
        }
        if let Some(target) = nav {
            self.state.show_history_position(target);
            self.tts.stop();
            self.copied_until = None;
            ui.ctx().request_repaint();
        }
    }
}

fn child_top_down(ui: &mut egui::Ui, rect: Rect) -> egui::Ui {
    let mut child = ui.new_child(UiBuilder::new().max_rect(rect).layout(Layout::top_down(Align::Min)));
    child.set_clip_rect(rect.intersect(ui.clip_rect()));
    child
}

fn draw_horizontal_divider(ui: &mut egui::Ui, color: Color32) {
    let (rect, _) =
        ui.allocate_exact_size(Vec2::new(ui.available_width(), 1.0), Sense::hover());
    paint_divider(ui, rect.left(), rect.right(), rect.center().y, color);
}

fn paint_divider(ui: &egui::Ui, left: f32, right: f32, y: f32, color: Color32) {
    ui.painter().line_segment(
        [Pos2::new(left, y), Pos2::new(right, y)],
        Stroke::new(1.0, color),
    );
}
