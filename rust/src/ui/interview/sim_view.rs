//! Vista de chat nativo en egui para el Simulador de entrevistas y práctica oral.

use eframe::egui::{self, Button, CornerRadius, Frame, Margin, RichText, ScrollArea, Stroke, TextEdit};

use crate::interview::parsing::SimulationTurn;
use crate::interview::simulation::{SimState, Speaker};
use crate::ui::tokens::{Palette, espacio, radio, tipo};

use super::InterviewScreen;

pub(super) fn render_simulator(
    state: &mut InterviewScreen,
    ui: &mut egui::Ui,
    ctx: &egui::Context,
    palette: Palette,
) {
    let pending = state.sim_pending.is_some();
    let dictating = state.dictation.is_some();
    let Some(sim) = state.sim.as_ref() else {
        if pending {
            ui.label(RichText::new("Iniciando simulacro con IA…").color(palette.muted));
        }
        return;
    };
    let finished = sim.state == SimState::Completed;
    let q_count = sim.question_count;
    let max_q = sim.max_questions;
    let type_label = sim.sim_type.label();

    let mut action_save = false;
    let mut action_finish = false;
    let mut action_reset = false;
    let mut action_send = false;
    let mut action_skip = false;
    let mut action_hint = false;
    let mut action_toggle_mic = false;

    ui.horizontal(|ui| {
        ui.label(RichText::new(format!("{type_label} · Pregunta {q_count}/{max_q}")).color(palette.muted));
        if !finished && ui.add_enabled(!pending && !dictating, Button::new("Finalizar")).clicked() {
            action_finish = true;
        }
        if ui.add_enabled(!pending && state.saving.is_none() && !sim.history.is_empty(), Button::new("Guardar en Historial")).clicked() {
            action_save = true;
        }
        if ui.add_enabled(!pending && !dictating, Button::new("Volver a preparación")).clicked() {
            action_reset = true;
        }
    });
    ui.add_space(espacio::S);

    let avail = (ui.available_height() - 135.0).max(180.0);
    ScrollArea::vertical()
        .max_height(avail)
        .stick_to_bottom(true)
        .show(ui, |ui| {
            for entry in &sim.history {
                let (label, fill) = match entry.speaker {
                    Speaker::Interviewer => ("Entrevistador", palette.surface),
                    Speaker::Candidate => ("Vos", palette.bg),
                };
                Frame::new()
                    .fill(fill)
                    .stroke(Stroke::new(1.0, palette.line))
                    .corner_radius(CornerRadius::same(radio::CONTROL))
                    .inner_margin(Margin::same(10))
                    .show(ui, |ui| {
                        ui.label(RichText::new(label).small().color(palette.muted));
                        ui.label(RichText::new(&entry.text).size(tipo::CUERPO));
                        if let Some(idx) = entry.turn_index
                            && let Some(turn) = sim.turns.get(idx)
                            && has_feedback(turn)
                        {
                            ui.add_space(espacio::S);
                            render_feedback(ui, turn, palette);
                        }
                    });
                ui.add_space(espacio::S);
            }
            if let Some(hint) = &state.sim_hint {
                ui.label(RichText::new(format!("Pista: {hint}")).color(palette.accent));
            }
            if pending {
                ui.label(RichText::new("El entrevistador está pensando…").color(palette.muted));
            }
            if finished {
                ui.add_space(espacio::S);
                ui.label(RichText::new(sim.report()).strong());
            }
        });

    ui.add_space(espacio::S);
    if !finished {
        ui.add(
            TextEdit::multiline(&mut state.sim_input)
                .desired_rows(3)
                .desired_width(f32::INFINITY)
                .hint_text("Escribí tu respuesta o dictá por micrófono (Vosk)…"),
        );
        ui.add_space(espacio::XS);
        ui.horizontal(|ui| {
            let can_send = !pending && !dictating && !state.sim_input.trim().is_empty();
            if ui.add_enabled(can_send, Button::new("Enviar respuesta")).clicked() {
                action_send = true;
            }
            let mic_label = if dictating {
                "Detener dictado (Vosk)"
            } else {
                "Dictar por micrófono (Vosk)"
            };
            if ui.add_enabled(!pending, Button::new(mic_label)).clicked() {
                action_toggle_mic = true;
            }
            if ui.add_enabled(!pending && !dictating, Button::new("Pista")).clicked() {
                action_hint = true;
            }
            if ui.add_enabled(!pending && !dictating, Button::new("Ya la sé (saltar)")).clicked() {
                action_skip = true;
            }
        });
    }

    if action_finish && let Some(sim) = &mut state.sim {
        sim.finish();
    }
    if action_send {
        state.submit_simulation_answer(ctx);
    }
    if action_toggle_mic {
        state.toggle_dictation(ctx);
    }
    if action_hint {
        state.request_hint(ctx);
    }
    if action_skip {
        state.skip_simulation_question(ctx);
    }
    if action_save {
        state.save_simulation(ctx);
    }
    if action_reset {
        state.reset_simulation();
    }
}

fn has_feedback(turn: &SimulationTurn) -> bool {
    !turn.feedback.is_empty()
        || !turn.strengths.is_empty()
        || !turn.improvements.is_empty()
        || !turn.example_answer.is_empty()
}

fn render_feedback(ui: &mut egui::Ui, turn: &SimulationTurn, palette: Palette) {
    Frame::new()
        .fill(palette.bg)
        .stroke(Stroke::new(1.0, palette.line))
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .inner_margin(Margin::same(8))
        .show(ui, |ui| {
            ui.label(RichText::new("Devolución del turno").strong().small());
            if !turn.feedback.is_empty() {
                ui.label(&turn.feedback);
            }
            if !turn.strengths.is_empty() {
                ui.label(RichText::new("Fortalezas:").small().color(palette.muted));
                for item in &turn.strengths {
                    ui.label(format!("• {item}"));
                }
            }
            if !turn.improvements.is_empty() {
                ui.label(RichText::new("Para mejorar:").small().color(palette.muted));
                for item in &turn.improvements {
                    ui.label(format!("• {item}"));
                }
            }
            if !turn.example_answer.is_empty() {
                ui.label(RichText::new("Respuesta ejemplo:").small().color(palette.muted));
                ui.label(&turn.example_answer);
            }
        });
}
