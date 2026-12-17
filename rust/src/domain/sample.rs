//! Turno de ejemplo y streamer demo para pruebas visuales sin audio real.

use std::thread;
use std::time::Duration;

use crossbeam_channel::{Receiver, Sender};

use super::events::{AppCommand, UiEvent};
use super::turn::Turn;

pub fn sample_f1_turn() -> Turn {
    Turn {
        turn_id: 1,
        question: "¿Qué es el F1-score, cómo se calcula y cuándo conviene usarlo frente a la exactitud en un problema de clasificación desbalanceado?".into(),
        answer: "El **F1-score** combina **precisión** y **exhaustividad** en una sola métrica. Se calcula como la **media armónica** entre las dos: el doble del producto dividido por su suma. Conviene usarlo cuando las clases están **desbalanceadas** y necesitás equilibrar **falsos positivos** y **falsos negativos**, porque la exactitud sola te puede engañar.".into(),
        ideas: vec![
            "Combina precisión y exhaustividad".into(),
            "Media armónica: 2 · (P · R) / (P + R)".into(),
            "Mejor que accuracy con clases desbalanceadas".into(),
        ],
        details: concat!(
            "Fórmula: F1 = 2 × (Precisión × Exhaustividad) / (Precisión + Exhaustividad).\n\n",
            "Precisión: de todo lo que el modelo marcó como positivo, cuánto era realmente positivo.\n\n",
            "Exhaustividad (recall): de todos los positivos reales, cuántos logró encontrar el modelo.\n\n",
            "Ejemplo 1 — Detección de fraude bancario: si solo el 1% de las operaciones son fraudulentas, un modelo que dice siempre 'no fraude' tiene 99% de exactitud pero F1 igual a 0. El F1 te muestra al instante que no está detectando los casos reales.\n\n",
            "Ejemplo 2 — Diagnóstico médico: en un estudio de detección temprana, dejar pasar un enfermo (falso negativo) es grave y alarmar de más (falso positivo) genera estudios innecesarios. El F1 penaliza si cualquiera de los dos cae."
        )
        .into(),
        heard: "Qué es el efe uno escor cómo se calcula y cuándo conviene usarlo frente a la exactitud en un problema desbalanceado".into(),
    }
}

/// Simula la llegada progresiva de una respuesta por el canal UI←workers
/// cuando se ejecuta con `--demo`, despertando la UI solo cuando hay datos.
pub fn spawn_demo_streamer(
    tx: Sender<UiEvent>,
    cmd_rx: Receiver<AppCommand>,
    wake_ui: impl Fn() + Send + 'static,
) {
    thread::spawn(move || {
        let sample = sample_f1_turn();
        let mut paused = false;

        let check_control = |paused: &mut bool| -> bool {
            while let Ok(cmd) = cmd_rx.try_recv() {
                match cmd {
                    AppCommand::TogglePause => *paused = !*paused,
                    AppCommand::SelectSubject(_) | AppCommand::ReloadSubjects | AppCommand::RefreshAudioSources | AppCommand::SelectAudioSource(_) => {
                        unreachable!("el modo demo no tiene selección de materia ni audio")
                    }
                    AppCommand::Stop => {
                        let _ = tx.send(UiEvent::StatusChanged(crate::domain::turn::SessionStatus::Stopped));
                        wake_ui();
                        return true;
                    }
                }
            }
            false
        };

        let _ = tx.send(UiEvent::HeardUpdated {
            text: sample.heard.clone(),
        });
        let _ = tx.send(UiEvent::TurnStarted {
            turn_id: sample.turn_id,
            question: sample.question.clone(),
            heard: sample.heard.clone(),
        });
        wake_ui();

        let answer_chunks: Vec<&str> = sample.answer.split_inclusive(' ').collect();
        for group in answer_chunks.chunks(4) {
            loop {
                if check_control(&mut paused) {
                    return;
                }
                if !paused {
                    break;
                }
                thread::sleep(Duration::from_millis(80));
            }
            thread::sleep(Duration::from_millis(120));
            let chunk: String = group.concat();
            if tx
                .send(UiEvent::AnswerDelta {
                    turn_id: sample.turn_id,
                    chunk,
                })
                .is_err()
            {
                return;
            }
            wake_ui();
        }

        let _ = tx.send(UiEvent::IdeasUpdated {
            turn_id: sample.turn_id,
            ideas: sample.ideas.clone(),
        });
        wake_ui();

        for paragraph in sample.details.split_inclusive("\n\n") {
            if check_control(&mut paused) {
                return;
            }
            thread::sleep(Duration::from_millis(180));
            if tx
                .send(UiEvent::DetailsDelta {
                    turn_id: sample.turn_id,
                    chunk: paragraph.to_owned(),
                })
                .is_err()
            {
                return;
            }
            wake_ui();
        }

        let _ = tx.send(UiEvent::TurnCompleted {
            turn_id: sample.turn_id,
        });
        wake_ui();
    });
}
