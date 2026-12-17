//! Pantalla Historial: listado paginado, búsqueda en hilo aparte, detalle, borrado y exportación.

mod detail;
mod list;
pub mod store;
mod worker;

use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant};

use eframe::egui::{
    self, Align, Button, CornerRadius, FontFamily, FontId, Frame, Layout, Margin, RichText,
    Stroke, Vec2,
};

use crate::history::database_path;
use crate::ui::fonts::{bold_family, semibold_family};
use crate::ui::tokens::{Palette, espacio, radio, tipo};

use detail::{DetailAction, export_payload, render_detail_column};
use list::{ListAction, render_list_column};
use store::{HistoryDetail, HistoryPage};
use worker::{HistoryCommand, HistoryUpdate, HistoryWorker};

const SEARCH_DEBOUNCE: Duration = Duration::from_millis(180);

pub struct HistoryScreenState {
    worker: Option<HistoryWorker>,
    page_data: HistoryPage,
    selected_id: Option<i64>,
    selected_detail: Option<HistoryDetail>,
    search_input: String,
    last_dispatched_query: String,
    search_dirty_since: Option<Instant>,
    loading: bool,
    next_request_id: u64,
    latest_page_request: u64,
    latest_detail_request: u64,
    confirm_delete_id: Option<i64>,
    copied_until: Option<Instant>,
    status_banner: Option<(String, bool)>,
    print_query_ms: bool,
    initial_page_ready: bool,
}

impl HistoryScreenState {
    pub fn new(ctx: &egui::Context, print_query_ms: bool) -> Self {
        let db_path: PathBuf = database_path();
        let wake_ctx = ctx.clone();
        let wake: Arc<dyn Fn() + Send + Sync> = Arc::new(move || wake_ctx.request_repaint());
        let (worker, initial_error) = match HistoryWorker::spawn(db_path, wake) {
            Ok(w) => (Some(w), None),
            Err(err) => (None, Some((err, true))),
        };
        let mut state = Self {
            worker,
            page_data: HistoryPage::empty(String::new(), 0, 0.0),
            selected_id: None,
            selected_detail: None,
            search_input: String::new(),
            last_dispatched_query: String::new(),
            search_dirty_since: None,
            loading: false,
            next_request_id: 0,
            latest_page_request: 0,
            latest_detail_request: 0,
            confirm_delete_id: None,
            copied_until: None,
            status_banner: initial_error,
            print_query_ms,
            initial_page_ready: false,
        };
        state.request_page(0, true);
        state
    }

    fn alloc_request_id(&mut self) -> u64 {
        self.next_request_id = self.next_request_id.saturating_add(1);
        self.next_request_id
    }

    fn request_page(&mut self, page: usize, auto_select_first: bool) {
        if self.worker.is_none() {
            return;
        }
        let query = self.search_input.trim().to_owned();
        let request_id = self.alloc_request_id();
        self.latest_page_request = request_id;
        self.last_dispatched_query = query.clone();
        self.search_dirty_since = None;
        self.loading = true;
        if let Some(worker) = &self.worker {
            let _ = worker.send(HistoryCommand::LoadPage {
                request_id,
                query,
                page,
                auto_select_first,
            });
        }
    }

    fn request_detail(&mut self, id: i64) {
        if self.worker.is_none() {
            return;
        }
        let request_id = self.alloc_request_id();
        self.latest_detail_request = request_id;
        self.selected_id = Some(id);
        self.confirm_delete_id = None;
        if let Some(worker) = &self.worker {
            let _ = worker.send(HistoryCommand::LoadDetail { request_id, id });
        }
    }

    fn drain_updates(&mut self) -> bool {
        let Some(worker) = &self.worker else {
            return false;
        };
        let mut updates = Vec::new();
        while let Some(upd) = worker.try_recv() {
            updates.push(upd);
        }
        let mut first_load_just_finished = false;
        for upd in updates {
            match upd {
                HistoryUpdate::PageLoaded {
                    request_id,
                    page,
                    auto_detail,
                } => {
                    if request_id < self.latest_page_request {
                        continue;
                    }
                    if !self.initial_page_ready {
                        self.initial_page_ready = true;
                        first_load_just_finished = true;
                        if self.print_query_ms {
                            println!(
                                "HISTORY_QUERY_MS={:.2} TOTAL={} SHOWN={}",
                                page.elapsed_ms,
                                page.total_matching,
                                page.items.len()
                            );
                        }
                    }
                    self.loading = false;
                    self.page_data = page;
                    if let Some(detail) = auto_detail {
                        self.selected_id = Some(detail.id);
                        self.selected_detail = Some(detail);
                    } else if self.page_data.items.is_empty() {
                        self.selected_id = None;
                        self.selected_detail = None;
                    }
                }
                HistoryUpdate::DetailLoaded { request_id, detail } => {
                    if request_id < self.latest_detail_request {
                        continue;
                    }
                    self.selected_detail = detail;
                }
                HistoryUpdate::Deleted {
                    request_id,
                    deleted_id,
                    page,
                    auto_detail,
                } => {
                    if request_id < self.latest_page_request {
                        continue;
                    }
                    self.loading = false;
                    self.page_data = page;
                    self.confirm_delete_id = None;
                    if self.selected_id == Some(deleted_id) {
                        self.selected_id = auto_detail.as_ref().map(|d| d.id);
                        self.selected_detail = auto_detail;
                    }
                    self.status_banner = Some(("Transcripción eliminada del historial.".into(), false));
                }
                HistoryUpdate::ExportFinished { message, is_error } => {
                    self.status_banner = Some((message, is_error));
                }
                HistoryUpdate::Error { request_id, message } => {
                    if request_id >= self.latest_page_request {
                        self.loading = false;
                    }
                    self.status_banner = Some((message, true));
                }
            }
        }
        first_load_just_finished
    }

    pub fn render(&mut self, ctx: &egui::Context, p: Palette) -> bool {
        let just_ready = self.drain_updates();
        if let Some(since) = self.search_dirty_since {
            if since.elapsed() >= SEARCH_DEBOUNCE {
                self.request_page(0, true);
            } else {
                ctx.request_repaint_after(SEARCH_DEBOUNCE.saturating_sub(since.elapsed()));
            }
        }

        let content_w = ctx.available_rect().width();
        let pad_x = if content_w < 1100.0 {
            espacio::L as i8
        } else {
            espacio::XL as i8
        };

        self.render_header(ctx, p, pad_x);

        egui::CentralPanel::default()
            .frame(
                Frame::new()
                    .fill(p.bg)
                    .inner_margin(Margin::symmetric(pad_x, espacio::M as i8)),
            )
            .show(ctx, |ui| {
                let available = ui.available_size();
                let gap = espacio::M;
                let left_w = if available.x < 980.0 { 250.0 } else { 290.0 };
                let right_w = (available.x - left_w - gap).max(260.0);
                let body_h = available.y.max(120.0);

                ui.horizontal_top(|ui| {
                    ui.spacing_mut().item_spacing.x = gap;
                    ui.allocate_ui_with_layout(
                        Vec2::new(left_w, body_h),
                        Layout::top_down(Align::Min),
                        |ui| {
                            let list_action = render_list_column(
                                ui,
                                p,
                                &mut self.search_input,
                                &self.page_data,
                                self.selected_id,
                                self.loading,
                            );
                            self.handle_list_action(list_action);
                        },
                    );
                    ui.allocate_ui_with_layout(
                        Vec2::new(right_w, body_h),
                        Layout::top_down(Align::Min),
                        |ui| {
                            let action = render_detail_column(
                                ui,
                                ctx,
                                p,
                                self.selected_detail.as_ref(),
                                &mut self.confirm_delete_id,
                                &mut self.copied_until,
                                self.status_banner.as_ref(),
                            );
                            self.handle_detail_action(action);
                        },
                    );
                });
            });
        just_ready
    }

    fn handle_list_action(&mut self, action: ListAction) {
        match action {
            ListAction::None => {}
            ListAction::SearchChanged => self.search_dirty_since = Some(Instant::now()),
            ListAction::SearchSubmit | ListAction::ClearSearch => self.request_page(0, true),
            ListAction::Select(id) => self.request_detail(id),
            ListAction::GoPage(page) => self.request_page(page, true),
        }
    }

    fn handle_detail_action(&mut self, action: DetailAction) {
        match action {
            DetailAction::None => {}
            DetailAction::Status { message, is_error } => {
                self.status_banner = Some((message, is_error));
            }
            DetailAction::Export(format) => {
                if let (Some(worker), Some(detail)) = (&self.worker, &self.selected_detail) {
                    let (heading, default_name, text) = export_payload(detail, format);
                    let _ = worker.send(HistoryCommand::ExportWithDialog {
                        format,
                        heading,
                        default_name,
                        text,
                    });
                }
            }
            DetailAction::ConfirmDelete { id, file_path } => {
                if self.worker.is_none() {
                    return;
                }
                let request_id = self.alloc_request_id();
                self.latest_page_request = request_id;
                self.loading = true;
                let reload_query = self.last_dispatched_query.clone();
                let reload_page = self.page_data.page;
                if let Some(worker) = &self.worker {
                    let _ = worker.send(HistoryCommand::Delete {
                        request_id,
                        id,
                        file_path,
                        reload_query,
                        reload_page,
                    });
                }
            }
        }
    }

    fn render_header(&mut self, ctx: &egui::Context, p: Palette, pad_x: i8) {
        egui::TopBottomPanel::top("history_header")
            .frame(
                Frame::new()
                    .fill(p.bg)
                    .inner_margin(Margin::symmetric(pad_x, espacio::M as i8)),
            )
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    ui.vertical(|ui| {
                        ui.label(
                            RichText::new("Historial de transcripciones")
                                .font(FontId::new(tipo::DISPLAY, bold_family()))
                                .color(p.text),
                        );
                        ui.label(
                            RichText::new("Revisá, buscá y exportá tus transcripciones guardadas.")
                                .font(FontId::new(tipo::ETIQUETA, FontFamily::Proportional))
                                .color(p.muted),
                        );
                    });
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        let refresh = Button::new(
                            RichText::new("Actualizar")
                                .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                                .color(p.accent),
                        )
                        .fill(p.surface)
                        .stroke(Stroke::new(1.0, p.line))
                        .corner_radius(CornerRadius::same(radio::CONTROL))
                        .min_size(Vec2::new(92.0, 30.0));
                        if ui.add_enabled(!self.loading, refresh).clicked() {
                            self.request_page(self.page_data.page, self.selected_id.is_none());
                        }
                        ui.add_space(espacio::S);
                        let summary_text = if self.loading {
                            "Consultando...".to_owned()
                        } else if self.page_data.query.is_empty() {
                            format!(
                                "{} registros  ·  {:.1} ms",
                                self.page_data.total_all, self.page_data.elapsed_ms
                            )
                        } else {
                            format!(
                                "{} de {} registros  ·  {:.1} ms",
                                self.page_data.total_matching,
                                self.page_data.total_all,
                                self.page_data.elapsed_ms
                            )
                        };
                        ui.label(
                            RichText::new(summary_text)
                                .font(FontId::new(tipo::CHICO, FontFamily::Proportional))
                                .color(p.muted),
                        );
                    });
                });
            });
    }
}

#[cfg(test)]
mod tests;
