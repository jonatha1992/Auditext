//! Renderizado egui de la pantalla Probar micrófono.

use eframe::egui::{
    self, Align, Button, Color32, ComboBox, CornerRadius, FontId, Frame, Layout, Margin, Rect,
    RichText, ScrollArea, Sense, Stroke, Vec2, pos2,
};

use crate::ui::fonts::{bold_family, semibold_family};
use crate::ui::tokens::{Palette, espacio, radio, tipo};

use super::levels::{
    StatusTone, TEST_DURATION_SECS, diagnose_live_level, live_level_label, meter_fill,
};
use super::{MicPhase, MicTestScreenState};

pub fn render_mic_test_screen(
    ctx: &egui::Context,
    p: Palette,
    state: &mut MicTestScreenState,
) {
    state.ensure_initialized(ctx);
    if state.is_busy() {
        ctx.request_repaint_after(std::time::Duration::from_millis(250));
    }
    let content_w = ctx.available_rect().width();
    let pad_x = if content_w < 1100.0 {
        espacio::L as i8
    } else {
        espacio::XL as i8
    };

    egui::TopBottomPanel::top("mic_test_header")
        .exact_height(64.0)
        .show_separator_line(false)
        .frame(Frame::new().fill(p.bg).inner_margin(Margin::symmetric(pad_x, 10)))
        .show(ctx, |ui| {
            ui.vertical(|ui| {
                ui.spacing_mut().item_spacing.y = 2.0;
                ui.label(
                    RichText::new("Probar micrófono")
                        .font(FontId::new(tipo::TITULO, bold_family()))
                        .color(p.text),
                );
                ui.label(
                    RichText::new(
                        "Comprobá señal, reproducción y transcripción antes de usar En vivo, Resolver o Práctica oral.",
                    )
                    .size(tipo::ETIQUETA)
                    .color(p.muted),
                );
            });
        });

    let rect = ctx.available_rect();
    ctx.layer_painter(egui::LayerId::new(
        egui::Order::Middle,
        egui::Id::new("mic_test_header_divider"),
    ))
    .hline(rect.x_range(), rect.top(), Stroke::new(1.0, p.line));

    egui::CentralPanel::default()
        .frame(Frame::new().fill(p.bg).inner_margin(Margin::symmetric(pad_x, espacio::M as i8)))
        .show(ctx, |ui| {
            ui.spacing_mut().item_spacing.y = espacio::M;
            render_setup_card(ui, ctx, p, state);
            render_result_card(ui, p, state);
        });
}

fn render_setup_card(
    ui: &mut egui::Ui,
    ctx: &egui::Context,
    p: Palette,
    state: &mut MicTestScreenState,
) {
    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .inner_margin(Margin::same(espacio::L as i8))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.spacing_mut().item_spacing.y = espacio::S;
            ui.label(
                RichText::new("MICRÓFONO A PROBAR")
                    .font(FontId::new(tipo::CHICO, bold_family()))
                    .color(p.accent),
            );

            let busy = state.is_busy();
            let has_mic = state.synthetic_pcm.is_some() || !state.devices.is_empty();
            let selected_label = state.selected_label();
            let narrow = ui.available_width() < 860.0;
            let combo_w = if narrow {
                ui.available_width().max(200.0)
            } else {
                (ui.available_width() - 455.0).max(220.0)
            };

            let render_buttons = |ui: &mut egui::Ui, state: &mut MicTestScreenState| {
                let refresh_btn = Button::new(
                    RichText::new("Actualizar")
                        .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                        .color(p.text),
                )
                .fill(p.sunken)
                .stroke(Stroke::new(1.0, p.line))
                .corner_radius(CornerRadius::same(radio::CONTROL))
                .min_size(Vec2::new(96.0, 32.0));
                if ui.add_enabled(!busy && !state.is_monitoring() && state.synthetic_pcm.is_none(), refresh_btn).clicked() {
                    state.refresh_devices(ctx);
                }

                let monitor_label = if state.is_monitoring() {
                    "Detener medidor"
                } else {
                    "Medir nivel"
                };
                let monitor_btn = Button::new(
                    RichText::new(monitor_label)
                        .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                        .color(if state.is_monitoring() { p.accent } else { p.text }),
                )
                .fill(if state.is_monitoring() { p.sel } else { p.sunken })
                .stroke(Stroke::new(1.0, if state.is_monitoring() { p.accent } else { p.line }))
                .corner_radius(CornerRadius::same(radio::CONTROL))
                .min_size(Vec2::new(120.0, 32.0));
                if ui.add_enabled(!busy && !state.devices.is_empty() && state.synthetic_pcm.is_none(), monitor_btn).clicked() {
                    state.toggle_monitor(ctx);
                }

                let test_label = match state.phase {
                    MicPhase::Recording => format!(
                        "Grabando... ({:.1}/{:.0} s)",
                        state.elapsed_secs,
                        TEST_DURATION_SECS
                    ),
                    MicPhase::Transcribing => "Transcribiendo...".into(),
                    _ if state.result.is_some() => "Repetir prueba".into(),
                    _ => "Grabar prueba de 5 segundos".into(),
                };
                let test_btn = Button::new(
                    RichText::new(test_label)
                        .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                        .color(p.on_accent),
                )
                .fill(p.accent)
                .stroke(Stroke::NONE)
                .corner_radius(CornerRadius::same(radio::CONTROL))
                .min_size(Vec2::new(210.0, 32.0));
                if ui.add_enabled(!busy && has_mic, test_btn).clicked() {
                    state.start_test(ctx);
                }
            };

            if narrow {
                render_mic_combo(ui, combo_w, &selected_label, busy, state);
                ui.horizontal_wrapped(|ui| {
                    ui.spacing_mut().item_spacing.x = espacio::S;
                    render_buttons(ui, state);
                });
            } else {
                ui.horizontal(|ui| {
                    ui.spacing_mut().item_spacing.x = espacio::S;
                    render_mic_combo(ui, combo_w, &selected_label, busy, state);
                    render_buttons(ui, state);
                });
            }
        });
}

fn render_mic_combo(
    ui: &mut egui::Ui,
    width: f32,
    selected_label: &str,
    busy: bool,
    state: &mut MicTestScreenState,
) {
    ui.add_enabled_ui(!busy && !state.is_monitoring() && state.synthetic_pcm.is_none(), |ui| {
        ComboBox::from_id_salt("mic_device_combo")
            .width(width)
            .selected_text(selected_label)
            .show_ui(ui, |ui| {
                if state.devices.is_empty() {
                    ui.label("Sin micrófonos");
                } else {
                    let mut next_idx = state.selected_idx;
                    for (idx, dev) in state.devices.iter().enumerate() {
                        if ui.selectable_label(idx == state.selected_idx, &dev.name).clicked() {
                            next_idx = idx;
                        }
                    }
                    state.selected_idx = next_idx;
                }
            });
    });
}

fn render_result_card(ui: &mut egui::Ui, p: Palette, state: &mut MicTestScreenState) {
    let available_h = ui.available_height().max(260.0);
    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .inner_margin(Margin::same(espacio::L as i8))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.set_min_height((available_h - espacio::XL).max(220.0));
            ui.spacing_mut().item_spacing.y = espacio::M;

            ui.add(
                egui::Label::new(
                    RichText::new(&state.status_text)
                        .font(FontId::new(tipo::CUERPO, bold_family()))
                        .color(tone_color(p, state.status_tone)),
                )
                .wrap(),
            );

            render_level_meter(ui, p, state);

            ui.label(
                RichText::new("TRANSCRIPCIÓN DE PRUEBA")
                    .font(FontId::new(tipo::CHICO, bold_family()))
                    .color(p.accent),
            );

            let box_h = (ui.available_height() - 56.0).clamp(110.0, 280.0);
            Frame::new()
                .fill(p.sunken)
                .stroke(Stroke::new(1.0, p.line))
                .corner_radius(CornerRadius::same(radio::CONTROL))
                .inner_margin(Margin::same(espacio::M as i8))
                .show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    ScrollArea::vertical()
                        .max_height(box_h)
                        .auto_shrink([false; 2])
                        .show(ui, |ui| {
                            ui.add(
                                egui::Label::new(
                                    RichText::new(&state.transcription_text)
                                        .size(tipo::CUERPO)
                                        .color(p.text),
                                )
                                .wrap(),
                            );
                        });
                });

            let has_result = state.result.is_some();
            let usable = state.synthetic_pcm.is_none() && state.evaluation.as_ref().is_some_and(|e| e.usable);
            ui.horizontal(|ui| {
                let play_btn = Button::new(
                    RichText::new("Escuchar grabación")
                        .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                        .color(if has_result { p.text } else { p.faint }),
                )
                .fill(p.sunken)
                .stroke(Stroke::new(1.0, p.line))
                .corner_radius(CornerRadius::same(radio::CONTROL))
                .min_size(Vec2::new(165.0, 34.0));
                if ui.add_enabled(has_result, play_btn).clicked() {
                    state.play_result();
                }

                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    let use_btn = Button::new(
                        RichText::new("Usar este micrófono")
                            .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                            .color(if usable { p.on_accent } else { p.faint }),
                    )
                    .fill(if usable { p.accent } else { p.sunken })
                    .stroke(if usable {
                        Stroke::NONE
                    } else {
                        Stroke::new(1.0, p.line)
                    })
                    .corner_radius(CornerRadius::same(radio::CONTROL))
                    .min_size(Vec2::new(175.0, 34.0));
                    if ui.add_enabled(usable, use_btn).clicked() {
                        state.use_microphone();
                    }
                });
            });
        });
}

fn render_level_meter(ui: &mut egui::Ui, p: Palette, state: &MicTestScreenState) {
    let stats = state.live_stats;
    let live_state = diagnose_live_level(stats);
    let (badge, badge_tone) = live_level_label(live_state);
    let fill_ratio = meter_fill(stats.peak);
    let rms_ratio = meter_fill(stats.rms);
    let bar_color = tone_color(p, badge_tone);

    ui.vertical(|ui| {
        ui.spacing_mut().item_spacing.y = espacio::XS;
        ui.horizontal(|ui| {
            ui.label(
                RichText::new(format!(
                    "Nivel · RMS {:.4} · Pico {:.2}",
                    stats.rms, stats.peak
                ))
                .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                .color(p.muted),
            );
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                ui.label(
                    RichText::new(badge)
                        .font(FontId::new(tipo::ETIQUETA, bold_family()))
                        .color(bar_color),
                );
            });
        });

        let desired = Vec2::new(ui.available_width(), 14.0);
        let (rect, _) = ui.allocate_exact_size(desired, Sense::hover());
        let painter = ui.painter();
        let cr = CornerRadius::same(radio::CONTROL);
        painter.rect_filled(rect, cr, p.sunken);
        painter.rect_stroke(rect, cr, Stroke::new(1.0, p.line), egui::StrokeKind::Inside);

        if rms_ratio > 0.0 {
            let rms_rect = Rect::from_min_max(
                rect.min,
                pos2(rect.left() + rect.width() * rms_ratio, rect.bottom()),
            );
            painter.rect_filled(rms_rect, cr, bar_color);
        }
        if fill_ratio > rms_ratio {
            let peak_x = (rect.left() + rect.width() * fill_ratio).min(rect.right() - 2.0);
            painter.line_segment(
                [pos2(peak_x, rect.top() + 2.0), pos2(peak_x, rect.bottom() - 2.0)],
                Stroke::new(2.0, p.text),
            );
        }
    });
}

fn tone_color(p: Palette, tone: StatusTone) -> Color32 {
    match tone {
        StatusTone::Muted => p.muted,
        StatusTone::Ok => p.ok,
        StatusTone::Warn => p.warn,
        StatusTone::Danger => p.danger,
    }
}
