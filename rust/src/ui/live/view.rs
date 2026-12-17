//! Renderizado egui de la pantalla Transcripción en vivo.

use std::time::Duration;

use eframe::egui::{
    self, Align, Button, Checkbox, ComboBox, CornerRadius, FontId, Frame, Layout, Margin,
    RichText, ScrollArea, Stroke, Vec2,
};

use crate::audio::sources::Source;
use crate::live::session::LiveStatus;
use crate::live::storage::format_duration;
use crate::ui::fonts::{bold_family, semibold_family};
use crate::ui::tokens::{Palette, espacio, radio, tipo};

use super::LiveScreenState;

pub fn render_live_screen(
    ctx: &egui::Context,
    p: Palette,
    live: &mut LiveScreenState,
    resolver_active: bool,
    on_stop_resolver: impl FnOnce(),
) {
    live.maybe_autostart(ctx);
    if live.is_active() {
        ctx.request_repaint_after(Duration::from_millis(250));
    }

    let content_w = ctx.available_rect().width();
    let pad_x = if content_w < 1100.0 {
        espacio::L as i8
    } else {
        espacio::XL as i8
    };

    render_header(ctx, p, live, pad_x);
    render_banners(ctx, p, live, resolver_active, pad_x, on_stop_resolver);

    egui::CentralPanel::default()
        .frame(Frame::new().fill(p.bg).inner_margin(Margin::symmetric(pad_x, espacio::M as i8)))
        .show(ctx, |ui| {
            ui.spacing_mut().item_spacing.y = espacio::M;
            render_toolbar(ctx, ui, p, live, resolver_active);
            render_config_card(ui, p, live);
            render_transcript_card(ui, p, live);
        });
}

fn render_header(ctx: &egui::Context, p: Palette, live: &LiveScreenState, pad_x: i8) {
    let dot = if live.is_stopping() {
        p.warn
    } else {
        match live.status {
            LiveStatus::Listening => p.accent,
            LiveStatus::Starting | LiveStatus::Paused => p.warn,
            LiveStatus::Unavailable => p.danger,
            LiveStatus::Idle | LiveStatus::Stopped => p.faint,
        }
    };
    let status_label = if live.is_stopping() {
        "Deteniendo…"
    } else {
        live.status.label()
    };

    egui::TopBottomPanel::top("live_header")
        .exact_height(46.0)
        .show_separator_line(false)
        .frame(Frame::new().fill(p.bg).inner_margin(Margin::symmetric(pad_x, 7)))
        .show(ctx, |ui| {
            ui.horizontal_centered(|ui| {
                ui.label(
                    RichText::new("Transcripción en vivo")
                        .font(FontId::new(tipo::TITULO, bold_family()))
                        .color(p.text),
                );
                ui.add_space(espacio::M);
                let (rect, _) = ui.allocate_exact_size(Vec2::splat(8.0), egui::Sense::hover());
                ui.painter().circle_filled(rect.center(), 4.0, dot);
                ui.label(
                    RichText::new(status_label)
                        .size(tipo::ETIQUETA)
                        .color(p.muted),
                );
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    ui.spacing_mut().item_spacing.x = espacio::L;
                    let words = live.buffer.word_count();
                    let words_label = if words == 1 {
                        "1 palabra".to_string()
                    } else {
                        format!("{words} palabras")
                    };
                    ui.label(
                        RichText::new(words_label)
                            .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                            .color(p.muted),
                    );
                    ui.label(
                        RichText::new(format_duration(live.elapsed_secs()))
                            .font(FontId::new(tipo::CUERPO, semibold_family()))
                            .color(p.text),
                    );
                });
            });
        });

    let rect = ctx.available_rect();
    ctx.layer_painter(egui::LayerId::new(
        egui::Order::Middle,
        egui::Id::new("live_header_divider"),
    ))
    .hline(rect.x_range(), rect.top(), Stroke::new(1.0, p.line));
}

fn render_banners(
    ctx: &egui::Context,
    p: Palette,
    live: &mut LiveScreenState,
    resolver_active: bool,
    pad_x: i8,
    on_stop_resolver: impl FnOnce(),
) {
    if resolver_active && !live.is_active() {
        let mut stop_and_start = false;
        egui::TopBottomPanel::top("live_conflict_notice")
            .frame(Frame::new().fill(p.surface).inner_margin(Margin::symmetric(pad_x, 7)))
            .show(ctx, |ui| {
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    let btn = Button::new(
                        RichText::new("Detener Resolver e iniciar")
                            .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                            .color(p.on_accent),
                    )
                    .fill(p.accent)
                    .stroke(Stroke::NONE)
                    .corner_radius(CornerRadius::same(radio::CONTROL))
                    .min_size(Vec2::new(178.0, 28.0));
                    if ui.add(btn).clicked() {
                        stop_and_start = true;
                    }
                    ui.with_layout(Layout::left_to_right(Align::Center), |ui| {
                        ui.add(
                            egui::Label::new(
                                RichText::new("Resolver está escuchando el audio. Detenelo para iniciar En vivo sin duplicar la captura.")
                                    .size(tipo::ETIQUETA)
                                    .color(p.warn),
                            )
                            .wrap(),
                        );
                    });
                });
            });
        if stop_and_start {
            on_stop_resolver();
            live.start(ctx);
        }
    }

    if let Some((detail, is_error)) = live.notice.clone() {
        let color = if is_error { p.warn } else { p.ok };
        let dismiss = egui::TopBottomPanel::top("live_notice")
            .frame(Frame::new().fill(p.surface).inner_margin(Margin::symmetric(pad_x, 7)))
            .show(ctx, |ui| {
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    let dismiss = ui.button("Descartar").clicked();
                    ui.with_layout(Layout::left_to_right(Align::Center), |ui| {
                        ui.add(egui::Label::new(RichText::new(&detail).size(tipo::ETIQUETA).color(color)).wrap());
                    });
                    dismiss
                })
                .inner
            })
            .inner;
        if dismiss {
            live.notice = None;
        }
    }
}

fn render_toolbar(
    ctx: &egui::Context,
    ui: &mut egui::Ui,
    p: Palette,
    live: &mut LiveScreenState,
    resolver_active: bool,
) {
    let active = live.is_active();
    let stopping = live.is_stopping();
    let can_pause = !stopping && matches!(live.status, LiveStatus::Listening | LiveStatus::Paused);
    let can_clear = !active && !live.buffer.is_empty();

    ui.horizontal_wrapped(|ui| {
        ui.spacing_mut().item_spacing.x = espacio::S;
        let (primary_label, primary_fill, primary_fg) = if stopping {
            ("Deteniendo…", p.warn, p.on_accent)
        } else if active {
            ("Detener", p.danger, p.on_accent)
        } else {
            ("Iniciar", p.accent, p.on_accent)
        };
        let primary = Button::new(
            RichText::new(primary_label)
                .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                .color(primary_fg),
        )
        .fill(primary_fill)
        .stroke(Stroke::NONE)
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .min_size(Vec2::new(108.0, 34.0));
        if ui.add_enabled(!stopping && (active || !resolver_active), primary).clicked() {
            if active {
                live.stop_and_save();
            } else {
                live.start(ctx);
            }
        }

        let pause_label = if live.status == LiveStatus::Paused {
            "Reanudar"
        } else {
            "Pausar"
        };
        let secondary = |label: &str, color: egui::Color32, min_w: f32| {
            Button::new(
                RichText::new(label)
                    .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                    .color(color),
            )
            .fill(p.surface)
            .stroke(Stroke::new(1.0, p.line))
            .corner_radius(CornerRadius::same(radio::CONTROL))
            .min_size(Vec2::new(min_w, 34.0))
        };
        if ui.add_enabled(can_pause, secondary(pause_label, p.text, 96.0)).clicked() {
            live.toggle_pause();
        }
        if ui.add_enabled(can_clear, secondary("Limpiar", p.warn, 88.0)).clicked() {
            live.clear();
        }
        if ui.add(secondary("Grabaciones", p.accent, 112.0)).clicked() {
            live.open_output_folder();
        }
    });
}

fn render_config_card(ui: &mut egui::Ui, p: Palette, live: &mut LiveScreenState) {
    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .inner_margin(Margin::symmetric(espacio::L as i8, espacio::M as i8))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.horizontal_wrapped(|ui| {
                ui.spacing_mut().item_spacing.x = espacio::M;
                if let Some(picker) = live.audio_picker.clone() {
                    let selected = picker.0.lock().expect("selector de audio").selected.clone();
                    ui.label(
                        RichText::new("Escuchar desde")
                            .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                            .color(p.muted),
                    );
                    let mut next_source = None;
                    let popup = ComboBox::from_id_salt("live_audio_source")
                        .width(240.0)
                        .truncate()
                        .selected_text(selected.label())
                        .show_ui(ui, |ui| {
                            let available = picker.0.lock().expect("selector de audio").available.clone();
                            for source in available.iter() {
                                let label = match source {
                                    Source::Application { pid, .. } => {
                                        format!("App: {} ({pid})", source.label())
                                    }
                                    _ => source.label().to_owned(),
                                };
                                if ui.selectable_label(source == &selected, label).clicked() {
                                    next_source = Some(source.clone());
                                }
                            }
                        });
                    if popup.response.clicked() && popup.inner.is_some() {
                        live.refresh_sources();
                    }
                    if let Some(source) = next_source {
                        live.select_source(source);
                    }
                    let refresh = Button::new(
                        RichText::new("Actualizar")
                            .font(FontId::new(tipo::CHICO, semibold_family()))
                            .color(p.text),
                    )
                    .fill(p.surface)
                    .stroke(Stroke::new(1.0, p.line))
                    .corner_radius(CornerRadius::same(radio::CONTROL))
                    .min_size(Vec2::new(78.0, 26.0));
                    if ui.add(refresh).clicked() {
                        live.refresh_sources();
                    }
                }

                ui.add(Checkbox::new(&mut live.save_txt, "Guardar TXT al detener"));
                ui.label(
                    RichText::new(format!("Carpeta: {}", live.output_dir.display()))
                        .size(tipo::CHICO)
                        .color(p.muted),
                );
            });
        });
}

fn render_transcript_card(ui: &mut egui::Ui, p: Palette, live: &LiveScreenState) {
    let remaining = ui.available_size();
    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .inner_margin(Margin::same(espacio::L as i8))
        .show(ui, |ui| {
            ui.set_min_size(Vec2::new(remaining.x.max(200.0), (remaining.y - 4.0).max(160.0)));
            ui.horizontal(|ui| {
                ui.label(
                    RichText::new("TRANSCRIPCIÓN EN VIVO")
                        .font(FontId::new(tipo::CHICO, bold_family()))
                        .color(p.accent),
                );
                if live.buffer.is_truncated() {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        ui.label(
                            RichText::new("Vista acotada a 64 KB; la sesión completa se guarda al detener.")
                                .size(tipo::CHICO)
                                .color(p.muted),
                        );
                    });
                }
            });
            ui.add_space(espacio::S);

            Frame::new()
                .fill(p.sunken)
                .corner_radius(CornerRadius::same(radio::CONTROL))
                .inner_margin(Margin::same(espacio::M as i8))
                .show(ui, |ui| {
                    ScrollArea::vertical()
                        .id_salt("live_transcript_scroll")
                        .auto_shrink([false; 2])
                        .stick_to_bottom(true)
                        .show(ui, |ui| {
                            let confirmed = live.buffer.visible_text();
                            let partial = live.buffer.partial_text();
                            if confirmed.is_empty() && partial.is_empty() {
                                ui.label(
                                    RichText::new("Pulsá Iniciar para comenzar a transcribir.")
                                        .size(tipo::CUERPO)
                                        .color(p.muted),
                                );
                            } else {
                                if !confirmed.is_empty() {
                                    ui.add(
                                        egui::Label::new(
                                            RichText::new(confirmed)
                                                .size(tipo::CUERPO)
                                                .color(p.text),
                                        )
                                        .wrap()
                                        .selectable(true),
                                    );
                                }
                                if !partial.is_empty() {
                                    if !confirmed.is_empty() {
                                        ui.add_space(espacio::XS);
                                    }
                                    ui.add(
                                        egui::Label::new(
                                            RichText::new(partial)
                                                .size(tipo::CUERPO)
                                                .color(p.muted),
                                        )
                                        .wrap(),
                                    );
                                }
                            }
                        });
                });
        });
}
