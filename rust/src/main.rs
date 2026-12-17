//! Punto de entrada de la app nativa egui de Resolver.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod audio;
mod coach;
mod config;
mod db;
mod detector;
mod diligence;
mod domain;
mod export;
mod files;
mod history;
mod interview;
mod live;
mod notebook_import;
mod paths;
mod rag;
mod stt;
mod tts;
mod ui;

use std::path::PathBuf;
use std::time::Instant;

use eframe::egui::{Pos2, ViewportBuilder};

use domain::events::{UiEvent, command_channel, event_channel};
use domain::sample::{sample_f1_turn, spawn_demo_streamer};
use domain::turn::{ResolverState, SessionStatus, Turn};
use stt::session::{AudioSource, spawn_live_session};
use ui::app::ResolverApp;
use ui::diagnostics::LaunchDiagnostics;
use ui::nav::Screen;
use ui::tokens::{DEFAULT_WINDOW_SIZE, MIN_WINDOW_SIZE};

struct CliOptions {
    demo: bool,
    static_sample: bool,
    initial_screen: Screen,
    transcribe_file: Option<PathBuf>,
    diligence_parity: Option<PathBuf>,
    import_notebook: Option<String>,
    import_subject: Option<String>,
    import_profile: Option<String>,
    import_index_dir: Option<PathBuf>,
    import_refresh: bool,
    list_notebooks: bool,
    open_import: bool,
    queue_files: Vec<PathBuf>,
    no_vad: bool,
    pcm_input: Option<PathBuf>,
    pcm_duration_secs: Option<u64>,
    pcm_once: bool,
    width: f32,
    height: f32,
    scale: Option<f32>,
    position: Option<Pos2>,
    screenshot_path: Option<PathBuf>,
    screenshot_after_turn: bool,
    exit_after_screenshot: bool,
    print_startup_ms: bool,
    test_stop_restart: bool,
}

impl CliOptions {
    fn parse(args: impl Iterator<Item = String>) -> Self {
        let mut opts = Self {
            demo: false,
            static_sample: false,
            initial_screen: Screen::Resolver,
            transcribe_file: None,
            diligence_parity: None,
            import_notebook: None,
            import_subject: None,
            import_profile: None,
            import_index_dir: None,
            import_refresh: false,
            list_notebooks: false,
            open_import: false,
            queue_files: Vec::new(),
            no_vad: false,
            pcm_input: None,
            pcm_duration_secs: None,
            pcm_once: false,
            width: DEFAULT_WINDOW_SIZE[0],
            height: DEFAULT_WINDOW_SIZE[1],
            scale: None,
            position: None,
            screenshot_path: None,
            screenshot_after_turn: false,
            exit_after_screenshot: false,
            print_startup_ms: false,
            test_stop_restart: false,
        };
        let mut pos_x: Option<f32> = None;
        let mut pos_y: Option<f32> = None;

        let mut iter = args.skip(1);
        while let Some(arg) = iter.next() {
            match arg.as_str() {
                "--demo" => opts.demo = true,
                "--static-sample" => opts.static_sample = true,
                "--screen" => {
                    if let Some(val) = iter.next() {
                        if let Some(screen) = Screen::from_cli(&val) {
                            opts.initial_screen = screen;
                        } else {
                            eprintln!("[cli] Pantalla desconocida '{val}', usando resolver");
                        }
                    }
                }
                "--pcm-input" => {
                    opts.pcm_input = iter.next().map(PathBuf::from);
                }
                "--transcribe-file" => {
                    opts.transcribe_file = iter.next().map(PathBuf::from);
                }
                "--diligence-parity" => {
                    opts.diligence_parity = iter.next().map(PathBuf::from);
                }
                "--import-notebook" => {
                    opts.import_notebook = iter.next();
                }
                "--subject" => {
                    opts.import_subject = iter.next();
                }
                "--profile" => {
                    opts.import_profile = iter.next();
                }
                "--index-dir" => {
                    opts.import_index_dir = iter.next().map(PathBuf::from);
                }
                "--refresh" => opts.import_refresh = true,
                "--list-notebooks" => opts.list_notebooks = true,
                "--open-import" => opts.open_import = true,
                "--queue-file" => opts.queue_files.extend(iter.next().map(PathBuf::from)),
                "--no-vad" => opts.no_vad = true,
                "--pcm-duration" => {
                    opts.pcm_duration_secs = iter.next().and_then(|v| v.parse::<u64>().ok());
                }
                "--pcm-once" => opts.pcm_once = true,
                "--print-startup-ms" => opts.print_startup_ms = true,
                "--test-stop-restart" => opts.test_stop_restart = true,
                "--screenshot-after-turn" => opts.screenshot_after_turn = true,
                "--exit-after-screenshot" => opts.exit_after_screenshot = true,
                "--width" => {
                    if let Some(val) = iter.next().and_then(|v| v.parse::<f32>().ok()) {
                        opts.width = val.max(MIN_WINDOW_SIZE[0]);
                    }
                }
                "--height" => {
                    if let Some(val) = iter.next().and_then(|v| v.parse::<f32>().ok()) {
                        opts.height = val.max(MIN_WINDOW_SIZE[1]);
                    }
                }
                "--scale" => {
                    if let Some(val) = iter.next().and_then(|v| v.parse::<f32>().ok()) {
                        opts.scale = Some(val.clamp(0.75, 3.0));
                    }
                }
                "--pos-x" => {
                    pos_x = iter.next().and_then(|v| v.parse::<f32>().ok());
                }
                "--pos-y" => {
                    pos_y = iter.next().and_then(|v| v.parse::<f32>().ok());
                }
                "--screenshot" => {
                    opts.screenshot_path = iter.next().map(PathBuf::from);
                }
                _ => {}
            }
        }
        if pos_x.is_some() || pos_y.is_some() {
            opts.position = Some(Pos2::new(pos_x.unwrap_or(0.0), pos_y.unwrap_or(0.0)));
        }
        opts
    }
}

fn require_data_home() {
    if let Err(err) = paths::data_home() {
        eprintln!("[rutas] {err}");
        std::process::exit(2);
    }
}

fn main() -> eframe::Result {
    let process_start = Instant::now();
    let opts = CliOptions::parse(std::env::args());

    if let Some(file_path) = opts.transcribe_file {
        if !paths::has_override("AUDITEXT_DB") {
            require_data_home();
        }
        let code = files::cli::run_headless_transcribe(&file_path, !opts.no_vad, true);
        std::process::exit(code);
    }
    if let Some(dir) = opts.diligence_parity {
        std::process::exit(diligence::parity::run_parity(&dir));
    }
    if opts.list_notebooks {
        let code = notebook_import::runner::run_headless_list(opts.import_profile.as_deref());
        std::process::exit(code);
    }
    if let Some(nb_id) = opts.import_notebook {
        if opts.import_index_dir.is_none() && !paths::has_override("AUDITEXT_RESOLVER_INDEX_DIR") {
            require_data_home();
        }
        let code = notebook_import::runner::run_headless_import(
            &nb_id,
            opts.import_subject.as_deref(),
            opts.import_profile.as_deref(),
            opts.import_index_dir.as_deref(),
            opts.import_refresh,
        );
        std::process::exit(code);
    }

    if !opts.queue_files.is_empty()
        && !matches!(opts.initial_screen, Screen::Archivos | Screen::Diligencia)
    {
        eprintln!("[cli] --queue-file requiere --screen archivos o --screen diligencia");
        std::process::exit(2);
    }

    require_data_home();
    let mut viewport = ViewportBuilder::default()
        .with_title("Auditext — Resolver preguntas")
        .with_inner_size([opts.width, opts.height])
        .with_min_inner_size(MIN_WINDOW_SIZE);

    if let Some(pos) = opts.position {
        viewport = viewport.with_position(pos);
    }

    let native_options = eframe::NativeOptions {
        viewport,
        ..Default::default()
    };

    let (event_tx, event_rx) = event_channel();
    let (cmd_tx, cmd_rx) = command_channel();

    eframe::run_native(
        "Auditext — Resolver preguntas",
        native_options,
        Box::new(move |cc| {
            if let Some(scale) = opts.scale {
                cc.egui_ctx.set_pixels_per_point(scale);
            }
            let wake_ctx = cc.egui_ctx.clone();
            let tts = tts::TtsController::new(event_tx.clone(), move || wake_ctx.request_repaint());
            let mut history_writer = None;
            let audio_picker = (!opts.demo && !opts.static_sample && opts.pcm_input.is_none())
                .then(audio::sources::AudioPicker::default);
            let mut live_pcm = None;
            let mut mic_pcm = None;
            let mut interview_pcm = None;
            let mut resolver_source = audio_picker.clone().map(AudioSource::Loopback);
            let mut session_event_rx = None;
            let initial_state = if opts.demo {
                let wake_ctx = cc.egui_ctx.clone();
                spawn_demo_streamer(event_tx.clone(), cmd_rx, move || {
                    wake_ctx.request_repaint();
                });
                ResolverState::new(Turn::empty(0), SessionStatus::Listening)
            } else if opts.static_sample {
                ResolverState::new(sample_f1_turn(), SessionStatus::Listening)
            } else if opts.initial_screen == Screen::EnVivo {
                live_pcm = opts.pcm_input.map(|path| (path, opts.pcm_duration_secs));
                ResolverState::new(Turn::empty(0), SessionStatus::Stopped)
            } else if opts.initial_screen == Screen::Microfono {
                mic_pcm = opts.pcm_input;
                ResolverState::new(Turn::empty(0), SessionStatus::Stopped)
            } else if opts.initial_screen == Screen::Entrevista {
                interview_pcm = opts.pcm_input.map(|path| AudioSource::SyntheticPcm {
                    path,
                    duration_secs: opts.pcm_duration_secs,
                    once: opts.pcm_once,
                });
                ResolverState::new(Turn::empty(0), SessionStatus::Stopped)
            } else if matches!(opts.initial_screen, Screen::Archivos | Screen::Diligencia) {
                ResolverState::new(Turn::empty(0), SessionStatus::Stopped)
            } else {
                let mut state = ResolverState::new(Turn::empty(0), SessionStatus::Starting);
                let db = history::database_path();
                match history::load(&db) {
                    Ok(turns) => state.preload_history(turns),
                    Err(err) => {
                        eprintln!("[historial] Error leyendo {}: {err}", db.display());
                        state.status_detail = Some("No se pudo abrir el historial guardado.".into());
                    }
                }
                if opts.print_startup_ms {
                    println!("HISTORY_PRELOADED={}", state.history_position().1);
                }
                let history_events = event_tx.clone();
                let history_wake = cc.egui_ctx.clone();
                match history::HistoryWriter::spawn(db, move |detail| {
                    if history_events.send(UiEvent::StatusNotice { status: None, detail }).is_ok() {
                        history_wake.request_repaint();
                    }
                }) {
                    Ok(writer) => history_writer = Some(writer),
                    Err(err) => {
                        eprintln!("[historial] Error iniciando el guardado: {err}");
                        state.status_detail = Some("No se pudo iniciar el guardado del historial.".into());
                    }
                }
                let wake_ctx = cc.egui_ctx.clone();
                let source = match opts.pcm_input {
                    Some(path) => AudioSource::SyntheticPcm {
                        path,
                        duration_secs: opts.pcm_duration_secs,
                        once: opts.pcm_once,
                    },
                    None => AudioSource::Loopback(audio_picker.clone().expect("selector de audio en vivo")),
                };
                resolver_source = Some(source.clone());
                let (session_tx, session_rx) = event_channel();
                session_event_rx = Some(session_rx);
                spawn_live_session(source, session_tx, cmd_rx, move || {
                    wake_ctx.request_repaint();
                });
                state
            };

            let diagnostics = LaunchDiagnostics {
                process_start,
                print_startup_ms: opts.print_startup_ms,
                screenshot_path: opts.screenshot_path,
                screenshot_after_turn: opts.screenshot_after_turn,
                required_turns: if opts.test_stop_restart { 2 } else { 1 },
                exit_after_screenshot: opts.exit_after_screenshot,
            };

            Ok(Box::new(
                ResolverApp::new(
                    cc,
                    initial_state,
                    event_tx,
                    event_rx,
                    cmd_tx,
                    tts,
                    diagnostics,
                    history_writer,
                )
                .with_resolver_source(resolver_source)
                .with_session_events(session_event_rx)
                .with_test_stop_restart(opts.test_stop_restart)
                .with_audio_picker(audio_picker)
                .with_live_pcm(live_pcm)
                .with_mic_pcm(mic_pcm)
                .with_interview_pcm(interview_pcm)
                .with_initial_screen(opts.initial_screen)
                .with_open_import(&cc.egui_ctx, opts.open_import)
                .with_files_queue(&cc.egui_ctx, opts.queue_files),
            ))
        }),
    )
}
