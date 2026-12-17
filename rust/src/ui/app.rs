//! Aplicación principal `ResolverApp` (eframe/egui) y ciclo de eventos.

use std::path::PathBuf;
use std::time::Instant;

use crossbeam_channel::{Receiver, Sender};
use eframe::egui::{self, Align, CornerRadius, Frame, Layout, Margin, Stroke, Vec2};

use crate::audio::sources::AudioPicker;
use crate::domain::events::{AppCommand, TtsState, UiEvent};
use crate::domain::turn::{ResolverState, SessionStatus};
use crate::history::HistoryWriter;
use crate::stt::session::AudioSource;
use crate::tts::TtsController;

use super::diagnostics::{DiagnosticsState, LaunchDiagnostics};
use super::diligence::DiligenceScreen;
use super::files::{FilesScreenState, view::render_files_screen};
use super::fonts::install_fonts;
use super::history_screen::HistoryScreenState;
use super::interview::InterviewScreen;
use super::live::{LiveScreenState, view::render_live_screen};
use super::mic_test::{MicTestScreenState, view::render_mic_test_screen};
use super::nav::{Screen, SidebarState, render_sidebar};
use super::notebook_import::NotebookImportDialog;
use super::settings::{SettingsSnapshot, render_settings};
use super::tokens::{OSCURO, Palette, espacio, radio};

pub struct ResolverApp {
    pub(super) state: ResolverState,
    pub(super) palette: Palette,
    pub(super) event_tx: Sender<UiEvent>,
    event_rx: Receiver<UiEvent>,
    pub(super) session_event_rx: Option<Receiver<UiEvent>>,
    pub(super) cmd_tx: Sender<AppCommand>,
    pub(super) resolver_source: Option<AudioSource>,
    pub(super) tts: TtsController,
    pub(super) copied_until: Option<Instant>,
    pub(super) audio_picker: Option<AudioPicker>,
    diagnostics: DiagnosticsState,
    pub(super) history_writer: Option<HistoryWriter>,
    active_screen: Screen,
    sidebar: SidebarState,
    settings: Option<SettingsSnapshot>,
    history_screen: Option<HistoryScreenState>,
    print_startup_ms: bool,
    test_stop_restart: u8,
    pub(super) live: LiveScreenState,
    files: FilesScreenState,
    mic_test: MicTestScreenState,
    diligence: DiligenceScreen,
    pub(super) interview: InterviewScreen,
    pub(super) notebook_import: NotebookImportDialog,
}

impl ResolverApp {
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        cc: &eframe::CreationContext<'_>,
        state: ResolverState,
        event_tx: Sender<UiEvent>,
        event_rx: Receiver<UiEvent>,
        cmd_tx: Sender<AppCommand>,
        tts: TtsController,
        diagnostics: LaunchDiagnostics,
        history_writer: Option<HistoryWriter>,
    ) -> Self {
        install_fonts(&cc.egui_ctx);
        apply_theme(&cc.egui_ctx, OSCURO);
        let print_startup_ms = diagnostics.print_startup_ms;
        Self {
            state,
            palette: OSCURO,
            event_tx,
            event_rx,
            session_event_rx: None,
            cmd_tx,
            resolver_source: None,
            tts,
            copied_until: None,
            diagnostics: DiagnosticsState::new(diagnostics),
            audio_picker: None,
            history_writer,
            active_screen: Screen::Resolver,
            sidebar: SidebarState::default(),
            settings: None,
            history_screen: None,
            print_startup_ms,
            test_stop_restart: 0,
            live: LiveScreenState::new(None, None),
            files: FilesScreenState::new(),
            mic_test: MicTestScreenState::new(None),
            diligence: DiligenceScreen::default(),
            interview: InterviewScreen::default(),
            notebook_import: NotebookImportDialog::default(),
        }
    }

    pub fn with_resolver_source(mut self, source: Option<AudioSource>) -> Self {
        self.resolver_source = source;
        self
    }

    pub fn with_session_events(mut self, rx: Option<Receiver<UiEvent>>) -> Self {
        self.session_event_rx = rx;
        self
    }

    pub fn with_test_stop_restart(mut self, enabled: bool) -> Self {
        if enabled { self.test_stop_restart = 1; }
        self
    }

    pub fn with_audio_picker(mut self, picker: Option<AudioPicker>) -> Self {
        self.live.audio_picker = picker.clone();
        self.audio_picker = picker;
        self
    }

    pub fn with_live_pcm(mut self, pcm: Option<(PathBuf, Option<u64>)>) -> Self {
        self.live = LiveScreenState::new(self.audio_picker.clone(), pcm);
        self
    }

    pub fn with_mic_pcm(mut self, pcm: Option<PathBuf>) -> Self {
        self.mic_test = MicTestScreenState::new(pcm);
        self
    }

    pub fn with_interview_pcm(
        mut self,
        replay: Option<crate::stt::session::AudioSource>,
    ) -> Self {
        self.interview.set_replay(replay);
        self
    }

    pub fn with_initial_screen(mut self, screen: Screen) -> Self {
        self.active_screen = screen;
        self
    }

    pub fn with_open_import(mut self, ctx: &egui::Context, open: bool) -> Self {
        if open {
            self.notebook_import.open(ctx);
        }
        self
    }

    pub fn with_files_queue(mut self, ctx: &egui::Context, paths: Vec<PathBuf>) -> Self {
        if !paths.is_empty() {
            if self.active_screen == Screen::Diligencia {
                self.diligence.queue(ctx, paths);
            } else {
                self.files.add_paths(paths);
                self.files.start_transcription(ctx);
            }
        }
        self
    }

    fn apply_ui_event(&mut self, event: UiEvent) {
        let completed = matches!(event, UiEvent::TurnCompleted { .. });
        if matches!(&event, UiEvent::TtsStateChanged(TtsState::Idle | TtsState::Failed(_))) {
            self.tts.finish();
        }
        let previous = self.state.displayed_turn().turn_id;
        if self.state.apply_event(event) && completed {
            if let Some(writer) = &self.history_writer
                && !writer.enqueue(&self.state.active_turn)
            {
                self.state.status_detail = Some("No se pudo guardar el turno en el historial.".into());
            }
            self.diagnostics.mark_turn_completed();
        }
        if self.state.displayed_turn().turn_id != previous {
            self.tts.stop();
            self.copied_until = None;
        }
    }

    fn drain_events(&mut self) {
        while let Ok(event) = self.event_rx.try_recv() {
            self.apply_ui_event(event);
        }
        let session_events: Vec<UiEvent> = self
            .session_event_rx
            .as_ref()
            .map(|rx| rx.try_iter().collect())
            .unwrap_or_default();
        for event in session_events {
            self.apply_ui_event(event);
        }
        if self.live.drain_events() {
            self.diagnostics.mark_turn_completed();
        }
        if self.mic_test.drain_events() {
            self.diagnostics.mark_turn_completed();
        }
        if self.files.drain_updates() {
            if self.active_screen != Screen::Archivos {
                self.files.on_leave();
            }
            self.diagnostics.mark_turn_completed();
        }
    }
}

impl eframe::App for ResolverApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        self.drain_events();
        if self.diligence.drain(ctx) {
            if self.active_screen != Screen::Diligencia {
                self.diligence.on_leave();
            }
            self.diagnostics.mark_turn_completed();
        }
        if self.interview.drain(ctx) {
            self.diagnostics.mark_turn_completed();
        }
        let prev_screen = self.active_screen;
        render_sidebar(ctx, self.palette, &mut self.active_screen, &mut self.sidebar);
        if prev_screen == Screen::Archivos && self.active_screen != Screen::Archivos {
            self.files.on_leave();
        }
        if prev_screen == Screen::Microfono && self.active_screen != Screen::Microfono {
            self.mic_test.on_leave();
        }
        if prev_screen == Screen::Diligencia && self.active_screen != Screen::Diligencia {
            self.diligence.on_leave();
        }

        match self.active_screen {
            Screen::Archivos => render_files_screen(ctx, self.palette, &mut self.files),
            Screen::Resolver => self.render_resolver_screen(ctx),
            Screen::EnVivo => {
                let resolver_active = !matches!(
                    self.state.status,
                    SessionStatus::Stopped | SessionStatus::Unavailable
                ) || self.interview.is_active();
                render_live_screen(ctx, self.palette, &mut self.live, resolver_active, || {
                    self.tts.stop();
                    self.state.stop();
                    let _ = self.cmd_tx.send(AppCommand::Stop);
                    self.session_event_rx = None;
                    self.interview.stop();
                });
            }
            Screen::Entrevista => {
                let resolver_active = !matches!(
                    self.state.status,
                    SessionStatus::Stopped | SessionStatus::Unavailable
                );
                self.interview
                    .render(ctx, self.palette, self.live.is_active(), resolver_active);
            }
            Screen::Microfono => {
                render_mic_test_screen(ctx, self.palette, &mut self.mic_test);
            }
            Screen::Diligencia => {
                self.diligence.render(ctx, self.palette);
            }
            Screen::Historial => {
                let print_ms = self.print_startup_ms;
                let screen = self
                    .history_screen
                    .get_or_insert_with(|| HistoryScreenState::new(ctx, print_ms));
                if screen.render(ctx, self.palette) {
                    self.diagnostics.mark_turn_completed();
                }
            }
            Screen::Ajustes => {
                let snapshot = self
                    .settings
                    .get_or_insert_with(SettingsSnapshot::collect);
                if render_settings(ctx, self.palette, snapshot) {
                    self.notebook_import.open(ctx);
                }
            }
        }

        if let Some(profile) = self.notebook_import.drain() {
            let subjects = crate::rag::catalog::local_subjects(&profile, None);
            if !subjects.is_empty() {
                self.state.subjects = subjects;
            }
            let _ = self.cmd_tx.send(AppCommand::ReloadSubjects);
        }
        self.notebook_import.render(ctx, self.palette);

        if self.test_stop_restart == 1 && self.diagnostics.completed_turns() >= 1 {
            self.stop_resolver_session();
            println!("TEST_STOPPED=1");
            self.test_stop_restart = 2;
            ctx.request_repaint();
        } else if self.test_stop_restart == 2
            && self.state.status == SessionStatus::Stopped
            && self.start_resolver_session(ctx)
        {
            println!("TEST_RESTARTED=1");
            self.test_stop_restart = 3;
        }
        self.diagnostics.on_frame(ctx);
    }

    fn on_exit(&mut self, _gl: Option<&eframe::glow::Context>) {
        let _ = self.cmd_tx.send(AppCommand::Stop);
        self.live.shutdown();
        self.files.shutdown();
        self.mic_test.shutdown();
        self.diligence.shutdown();
        self.interview.shutdown();
        self.notebook_import.shutdown();
    }
}

impl ResolverApp {
    fn render_resolver_screen(&mut self, ctx: &egui::Context) {
        self.render_header(ctx);

        let p = self.palette;
        let pad_x = if ctx.available_rect().width() < 1100.0 {
            espacio::L as i8
        } else {
            espacio::XL as i8
        };

        egui::CentralPanel::default()
            .frame(
                Frame::new()
                    .fill(p.bg)
                    .inner_margin(Margin::symmetric(pad_x, espacio::M as i8)),
            )
            .show(ctx, |ui| {
                self.render_question_card(ui);
                ui.add_space(10.0);

                let available = ui.available_size();
                let gap = espacio::M;
                let cols_width = (available.x - gap).max(320.0);
                let left_w = (cols_width * (2.0 / 3.0)).floor();
                let right_w = (cols_width - left_w).max(160.0);
                let body_h = available.y.max(0.0);

                ui.horizontal_top(|ui| {
                    ui.spacing_mut().item_spacing.x = gap;
                    ui.allocate_ui_with_layout(
                        Vec2::new(left_w, body_h),
                        Layout::top_down(Align::Min),
                        |ui| {
                            self.render_main_column(ui, ctx);
                        },
                    );
                    ui.allocate_ui_with_layout(
                        Vec2::new(right_w, body_h),
                        Layout::top_down(Align::Min),
                        |ui| {
                            self.render_side_column(ui);
                        },
                    );
                });
            });
    }
}

fn apply_theme(ctx: &egui::Context, p: Palette) {
    let mut visuals = egui::Visuals::dark();
    visuals.panel_fill = p.bg;
    visuals.window_fill = p.bg;
    visuals.extreme_bg_color = p.sunken;
    visuals.faint_bg_color = p.surface;
    visuals.widgets.noninteractive.bg_fill = p.surface;
    visuals.widgets.noninteractive.fg_stroke = Stroke::new(1.0, p.text);
    visuals.widgets.inactive.bg_fill = p.surface;
    visuals.widgets.inactive.bg_stroke = Stroke::new(1.0, p.line);
    visuals.widgets.inactive.fg_stroke = Stroke::new(1.0, p.text);
    visuals.widgets.inactive.corner_radius = CornerRadius::same(radio::CONTROL);
    visuals.widgets.hovered.bg_fill = p.surface;
    visuals.widgets.hovered.bg_stroke = Stroke::new(1.0, p.faint);
    visuals.widgets.hovered.fg_stroke = Stroke::new(1.0, p.text);
    visuals.widgets.hovered.corner_radius = CornerRadius::same(radio::CONTROL);
    visuals.widgets.active.bg_fill = p.sel;
    visuals.widgets.active.bg_stroke = Stroke::new(1.0, p.accent);
    visuals.widgets.active.fg_stroke = Stroke::new(1.0, p.text);
    visuals.widgets.active.corner_radius = CornerRadius::same(radio::CONTROL);
    visuals.selection.bg_fill = p.sel;
    visuals.selection.stroke = Stroke::new(1.0, p.accent);
    ctx.set_visuals(visuals);
}
