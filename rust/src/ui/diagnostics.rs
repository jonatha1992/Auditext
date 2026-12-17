//! Métricas de arranque, latencia de primer frame y diagnóstico headless.

use std::fs::File;
use std::io::{self, BufWriter, Write};
use std::path::PathBuf;
use std::time::Instant;

use eframe::egui::{self, Event, ViewportCommand};

pub struct LaunchDiagnostics {
    pub process_start: Instant,
    pub print_startup_ms: bool,
    pub screenshot_path: Option<PathBuf>,
    pub screenshot_after_turn: bool,
    pub exit_after_screenshot: bool,
    pub required_turns: u32,
}

pub struct DiagnosticsState {
    config: LaunchDiagnostics,
    rendered_frames: u32,
    turn_completed_frames: u32,
    completed_turns: u32,
    screenshot_requested: bool,
}

impl DiagnosticsState {
    pub fn new(config: LaunchDiagnostics) -> Self {
        Self {
            config,
            rendered_frames: 0,
            turn_completed_frames: 0,
            completed_turns: 0,
            screenshot_requested: false,
        }
    }

    pub fn mark_turn_completed(&mut self) {
        self.completed_turns = self.completed_turns.saturating_add(1);
    }

    pub fn completed_turns(&self) -> u32 {
        self.completed_turns
    }

    pub fn on_frame(&mut self, ctx: &egui::Context) {
        self.rendered_frames = self.rendered_frames.saturating_add(1);
        if self.rendered_frames == 1 && self.config.print_startup_ms {
            let elapsed_ms = self.config.process_start.elapsed().as_secs_f64() * 1000.0;
            println!("FIRST_FRAME_MS={elapsed_ms:.2}");
            println!("PIXELS_PER_POINT={:.2}", ctx.pixels_per_point());
            let _ = io::stdout().flush();
        }

        let required = self.config.required_turns.max(1);
        if self.completed_turns >= required {
            self.turn_completed_frames = self.turn_completed_frames.saturating_add(1);
        }
        let ready_for_screenshot = if self.config.screenshot_after_turn {
            self.completed_turns >= required && self.turn_completed_frames >= 2
        } else {
            self.rendered_frames == 2
        };
        if ready_for_screenshot
            && !self.screenshot_requested
            && self.config.screenshot_path.is_some()
        {
            self.screenshot_requested = true;
            ctx.send_viewport_cmd(ViewportCommand::Screenshot(Default::default()));
        }

        if let Some(target_path) = self.config.screenshot_path.clone() {
            let captured = ctx.input(|input| {
                input.events.iter().find_map(|event| match event {
                    Event::Screenshot { image, .. } => Some(image.clone()),
                    _ => None,
                })
            });
            if let Some(image) = captured {
                match save_color_image_png(&target_path, &image) {
                    Ok(()) => {
                        println!("SCREENSHOT_SAVED={}", target_path.display());
                        let _ = io::stdout().flush();
                    }
                    Err(err) => {
                        eprintln!("Error guardando captura {}: {err}", target_path.display());
                    }
                }
                self.config.screenshot_path = None;
                if self.config.exit_after_screenshot {
                    ctx.send_viewport_cmd(ViewportCommand::Close);
                }
            }
        }
    }
}

fn save_color_image_png(path: &PathBuf, image: &egui::ColorImage) -> io::Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let file = File::create(path)?;
    let writer = BufWriter::new(file);
    let mut encoder = png::Encoder::new(writer, image.size[0] as u32, image.size[1] as u32);
    encoder.set_color(png::ColorType::Rgba);
    encoder.set_depth(png::BitDepth::Eight);
    let mut png_writer = encoder
        .write_header()
        .map_err(|err| io::Error::other(err.to_string()))?;
    let mut raw = Vec::with_capacity(image.pixels.len() * 4);
    for pixel in &image.pixels {
        raw.extend_from_slice(&pixel.to_srgba_unmultiplied());
    }
    png_writer
        .write_image_data(&raw)
        .map_err(|err| io::Error::other(err.to_string()))?;
    Ok(())
}
