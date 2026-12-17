use eframe::egui::{self, Button, ComboBox, RichText, ScrollArea, Slider, TextEdit};

use crate::domain::turn::{ResolverState, SessionStatus, Turn};
use crate::interview::simulation::SimulationType;
use crate::ui::rich_text;
use crate::ui::tokens::{Palette, espacio, tipo};

use super::{InterviewScreen, sim_view};

pub(super) fn render(state: &mut InterviewScreen, ctx: &egui::Context, palette: Palette, live_busy: bool, resolver_busy: bool) {
    egui::CentralPanel::default().show(ctx, |ui| {
        ui.heading("Entrevista");
        if let Some(detail) = &state.notice {
            ui.label(detail);
        }
        if let Some(detail) = &state.coach.status_detail {
            ui.label(detail);
        }
        ui.add_space(espacio::M);
        if state.sim.is_some() || state.sim_pending.is_some() {
            sim_view::render_simulator(state, ui, ctx, palette);
        } else if state.live.is_some() || !state.coach.active_turn.question.is_empty() {
            render_live(state, ui, ctx, palette);
        } else {
            render_preparation(state, ui, ctx, live_busy, resolver_busy);
        }
    });
}

fn render_live(state: &mut InterviewScreen, ui: &mut egui::Ui, ctx: &egui::Context, palette: Palette) {
    ui.horizontal(|ui| {
        ui.label(state.coach.status.label());
        if state.live.is_some() && ui.button("Detener y guardar").clicked() {
            state.stop();
        }
        if state.live.is_none() && state.can_start_new_session()
            && ui.button("Nueva entrevista").clicked()
        {
            state.coach = ResolverState::new(Turn::empty(0), SessionStatus::Stopped);
            state.notice = None;
        }
        retry_save(state, ui, ctx);
    });
    let (position, total) = state.coach.history_position();
    if total > 1 {
        ui.horizontal(|ui| {
            if ui.add_enabled(position > 1, Button::new("Anterior")).clicked() {
                state.coach.show_history_position(position - 1);
            }
            ui.label(format!("Pregunta {position} de {total}"));
            if ui.add_enabled(position < total, Button::new("Siguiente")).clicked() {
                state.coach.show_history_position(position + 1);
            }
        });
    }
    ScrollArea::vertical().show(ui, |ui| {
        let turn = state.coach.displayed_turn();
        if !turn.question.is_empty() {
            ui.label(RichText::new("PREGUNTA DETECTADA").color(palette.muted));
            ui.label(RichText::new(&turn.question).size(tipo::PREGUNTA));
            ui.add_space(espacio::M);
            ui.label(RichText::new("PARA DECIR").color(palette.muted));
            let job = rich_text::build_answer_layout_job(
                &turn.answer,
                tipo::PREGUNTA,
                palette.text,
                palette.accent,
                ui.available_width(),
            );
            ui.label(job);
            if !turn.answer.is_empty() && ui.button("Copiar respuesta").clicked() {
                ctx.copy_text(rich_text::strip_bold_markers(&turn.answer));
            }
            if !turn.ideas.is_empty() {
                ui.add_space(espacio::M);
                ui.label(RichText::new("IDEAS CLAVE").color(palette.muted));
                for idea in &turn.ideas {
                    ui.label(idea);
                }
            }
            if !turn.details.is_empty() {
                ui.add_space(espacio::M);
                ui.label(RichText::new("DETALLES Y EJEMPLOS").color(palette.muted));
                ui.label(&turn.details);
            }
        }
        if !state.coach.displayed_heard().is_empty() {
            ui.add_space(espacio::M);
            ui.label(RichText::new("PREGUNTA ESCUCHADA").color(palette.muted));
            ui.label(state.coach.displayed_heard());
        }
    });
}

fn render_preparation(
    state: &mut InterviewScreen,
    ui: &mut egui::Ui,
    ctx: &egui::Context,
    live_busy: bool,
    resolver_busy: bool,
) {
    ScrollArea::vertical().show(ui, |ui| {
        ui.heading("Preparación");
        ui.label("Puesto o materia");
        ui.add(TextEdit::singleline(&mut state.preparation.role).char_limit(200).desired_width(480.0));
        ui.label("Notas o experiencia relevante");
        ui.add(TextEdit::multiline(&mut state.preparation.notes).char_limit(16_000).desired_width(480.0).desired_rows(4));
        ui.add_space(espacio::S);
        ui.label("Material indexado");
        ComboBox::from_id_salt("interview-material")
            .selected_text(state.preparation.subject.as_ref().map_or("Sin material indexado", |s| s.title.as_str()))
            .show_ui(ui, |ui| {
                ui.selectable_value(&mut state.preparation.subject, None, "Sin material indexado");
                for subject in &state.subjects {
                    ui.selectable_value(&mut state.preparation.subject, Some(subject.clone()), subject.title.as_str());
                }
            });
        ui.add_space(espacio::M);
        ui.label("Escuchar desde (sesión en vivo)");
        ui.horizontal(|ui| {
            ComboBox::from_id_salt("interview-audio")
                .selected_text(state.preparation.audio.label())
                .show_ui(ui, |ui| {
                    for source in &state.sources {
                        ui.selectable_value(&mut state.preparation.audio, source.clone(), source.label());
                    }
                });
            if ui.add_enabled(state.source_refresh.is_none(), Button::new("Actualizar fuentes")).clicked() {
                state.refresh_audio(ctx);
            }
        });
        ui.add_space(espacio::M);
        if live_busy || resolver_busy {
            ui.label("Detené la captura activa antes de iniciar una entrevista en vivo.");
        }
        if ui.add_enabled(!live_busy && !resolver_busy && state.can_start_new_session(), Button::new("Iniciar entrevista en vivo")).clicked() {
            state.start_live(ctx);
        }
        ui.add_space(espacio::L);
        ui.separator();
        ui.add_space(espacio::M);
        ui.heading("Simulador con IA");
        ui.horizontal(|ui| {
            ComboBox::from_id_salt("sim-type")
                .selected_text(state.sim_type.label())
                .show_ui(ui, |ui| {
                    for kind in SimulationType::ALL {
                        ui.selectable_value(&mut state.sim_type, kind, kind.label());
                    }
                });
            ui.add(Slider::new(&mut state.sim_max_questions, 2..=12).text("preguntas"));
        });
        ui.add_space(espacio::S);
        if ui.add_enabled(state.can_start_new_session(), Button::new("Iniciar simulación con IA")).clicked() {
            state.start_simulation(ctx);
        }
        retry_save(state, ui, ctx);
    });
}

fn retry_save(state: &mut InterviewScreen, ui: &mut egui::Ui, ctx: &egui::Context) {
    if state.saving.is_some() {
        ui.label("Guardando sesión…");
    }
    if state.unsaved.is_some() {
        if ui.button("Reintentar guardado").clicked()
            && let Some(transcript) = state.unsaved.take()
        {
            state.save(Some(ctx), transcript);
        }
        if ui.button("Descartar").clicked() {
            state.discard_unsaved();
        }
    }
}
