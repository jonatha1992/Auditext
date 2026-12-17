//! Pantalla Ajustes: rutas reales en uso, motor STT y estado de claves sin exponer valores.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::process::Command;

use eframe::egui::{
    self, Align, Button, CornerRadius, FontId, Frame, Layout, Margin, RichText, ScrollArea,
    Stroke, Vec2,
};

use crate::coach::keys::{collect_api_keys, load_dotenv_map};
use crate::history::database_path;
use crate::rag::catalog::default_index_root;
use crate::stt::config::discover_stt_config;
use crate::stt::session::find_dotenv_path;

use super::fonts::{bold_family, semibold_family};
use super::tokens::{Palette, espacio, radio, tipo};

const PROVIDER_SPECS: &[(&str, &str)] = &[
    ("DeepSeek", "DEEPSEEK_API_KEY"),
    ("Groq", "GROQ_API_KEY"),
    ("NVIDIA", "NVIDIA_API_KEY"),
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProviderKeyStatus {
    pub name: &'static str,
    pub present: bool,
    pub count: usize,
}

#[derive(Debug, Clone)]
pub struct SettingsSnapshot {
    pub version: &'static str,
    pub db_path: PathBuf,
    pub db_exists: bool,
    pub index_dir: PathBuf,
    pub index_dir_exists: bool,
    pub stt_binary: Option<PathBuf>,
    pub stt_model: Option<PathBuf>,
    pub stt_error: Option<&'static str>,
    pub dotenv_path: Option<PathBuf>,
    pub providers: Vec<ProviderKeyStatus>,
    pub open_error: Option<String>,
}

impl SettingsSnapshot {
    pub fn collect() -> Self {
        let db_path = database_path();
        let db_exists = db_path.is_file();
        let index_dir = default_index_root();
        let index_dir_exists = index_dir.is_dir();
        let (stt_binary, stt_model, stt_error) = match discover_stt_config() {
            Ok(cfg) => (Some(cfg.binary_path), Some(cfg.model_dir), None),
            Err(err) => (None, None, Some(err.status_message())),
        };
        let dotenv_path = find_dotenv_path();
        let dotenv = dotenv_path.as_deref().map(load_dotenv_map);
        let providers = collect_provider_statuses(dotenv.as_ref());
        Self {
            version: env!("CARGO_PKG_VERSION"),
            db_path,
            db_exists,
            index_dir,
            index_dir_exists,
            stt_binary,
            stt_model,
            stt_error,
            dotenv_path,
            providers,
            open_error: None,
        }
    }

    pub fn data_folder(&self) -> PathBuf {
        self.db_path
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .map(Path::to_path_buf)
            .unwrap_or_else(|| PathBuf::from("."))
    }

    pub fn open_data_folder(&mut self) {
        let dir = self.data_folder();
        let result = open_folder_in_os(&dir);
        self.open_error = result.err();
    }
}

fn collect_provider_statuses(
    dotenv: Option<&HashMap<String, String>>,
) -> Vec<ProviderKeyStatus> {
    PROVIDER_SPECS
        .iter()
        .map(|&(name, prefix)| {
            let count = collect_api_keys(prefix, dotenv).len();
            ProviderKeyStatus {
                name,
                present: count > 0,
                count,
            }
        })
        .collect()
}

fn open_folder_in_os(dir: &Path) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    let mut cmd = {
        let mut c = Command::new("explorer");
        c.arg(dir);
        c
    };
    #[cfg(target_os = "macos")]
    let mut cmd = {
        let mut c = Command::new("open");
        c.arg(dir);
        c
    };
    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    let mut cmd = {
        let mut c = Command::new("xdg-open");
        c.arg(dir);
        c
    };
    cmd.spawn()
        .map(|_| ())
        .map_err(|err| format!("No se pudo abrir la carpeta de datos: {err}"))
}

pub fn render_settings(ctx: &egui::Context, p: Palette, snapshot: &mut SettingsSnapshot) -> bool {
    let content_w = ctx.available_rect().width();
    let pad_x = if content_w < 1100.0 {
        espacio::L as i8
    } else {
        espacio::XL as i8
    };

    egui::TopBottomPanel::top("settings_header")
        .exact_height(46.0)
        .show_separator_line(false)
        .frame(Frame::new().fill(p.bg).inner_margin(Margin::symmetric(pad_x, 7)))
        .show(ctx, |ui| {
            ui.horizontal_centered(|ui| {
                ui.label(
                    RichText::new("Ajustes")
                        .font(FontId::new(tipo::TITULO, bold_family()))
                        .color(p.text),
                );
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    let refresh = Button::new(
                        RichText::new("Actualizar")
                            .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                            .color(p.text),
                    )
                    .fill(p.surface)
                    .stroke(Stroke::new(1.0, p.line))
                    .corner_radius(CornerRadius::same(radio::CONTROL))
                    .min_size(Vec2::new(92.0, 28.0));
                    if ui.add(refresh).clicked() {
                        *snapshot = SettingsSnapshot::collect();
                    }
                });
            });
        });

    let rect = ctx.available_rect();
    ctx.layer_painter(egui::LayerId::new(
        egui::Order::Middle,
        egui::Id::new("settings_header_divider"),
    ))
    .hline(rect.x_range(), rect.top(), Stroke::new(1.0, p.line));

    let mut open_import = false;
    egui::CentralPanel::default()
        .frame(Frame::new().fill(p.bg).inner_margin(Margin::symmetric(pad_x, espacio::M as i8)))
        .show(ctx, |ui| {
            ScrollArea::vertical().auto_shrink([false; 2]).show(ui, |ui| {
                ui.spacing_mut().item_spacing.y = espacio::M;

                render_card(ui, p, "Datos y rutas", |ui| {
                    render_kv_row(
                        ui,
                        p,
                        "Base de datos (auditext.db)",
                        &snapshot.db_path.display().to_string(),
                        if snapshot.db_exists {
                            ("En uso", p.ok)
                        } else {
                            ("Se creará al guardar", p.warn)
                        },
                    );
                    render_kv_row(
                        ui,
                        p,
                        "Carpeta de índices",
                        &snapshot.index_dir.display().to_string(),
                        if snapshot.index_dir_exists {
                            ("Encontrada", p.ok)
                        } else {
                            ("No encontrada", p.warn)
                        },
                    );
                    ui.add_space(espacio::XS);
                    ui.horizontal(|ui| {
                        let open_btn = Button::new(
                            RichText::new("Abrir carpeta de datos")
                                .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                                .color(p.on_accent),
                        )
                        .fill(p.accent)
                        .stroke(Stroke::NONE)
                        .corner_radius(CornerRadius::same(radio::CONTROL))
                        .min_size(Vec2::new(180.0, 32.0));
                        if ui.add(open_btn).clicked() {
                            snapshot.open_data_folder();
                        }
                        let import_btn = Button::new(
                            RichText::new("Importar desde NotebookLM")
                                .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                                .color(p.text),
                        )
                        .fill(p.bg)
                        .stroke(Stroke::new(1.0, p.line))
                        .corner_radius(CornerRadius::same(radio::CONTROL))
                        .min_size(Vec2::new(196.0, 32.0));
                        if ui.add(import_btn).clicked() {
                            open_import = true;
                        }
                    });
                    if let Some(err) = &snapshot.open_error {
                        ui.label(RichText::new(err).size(tipo::ETIQUETA).color(p.danger));
                    }
                });

                render_card(ui, p, "Motor de voz (STT)", |ui| {
                    if let Some(bin) = &snapshot.stt_binary {
                        render_kv_row(
                            ui,
                            p,
                            "Binario STT",
                            &bin.display().to_string(),
                            ("Encontrado", p.ok),
                        );
                    } else {
                        let msg = snapshot.stt_error.unwrap_or("No encontrado");
                        render_kv_row(ui, p, "Binario STT", msg, ("Falta", p.danger));
                    }
                    if let Some(model) = &snapshot.stt_model {
                        render_kv_row(
                            ui,
                            p,
                            "Modelo Vosk",
                            &model.display().to_string(),
                            ("Encontrado", p.ok),
                        );
                    }
                });

                render_card(ui, p, "Claves de proveedores de IA", |ui| {
                    let env_note = match &snapshot.dotenv_path {
                        Some(path) => format!("Archivo .env: {}", path.display()),
                        None => "Archivo .env: no encontrado (solo variables de entorno)".into(),
                    };
                    ui.label(RichText::new(env_note).size(tipo::ETIQUETA).color(p.muted));
                    ui.add_space(espacio::XS);
                    for prov in &snapshot.providers {
                        let (status, color) = if prov.present {
                            (format!("Presente ({})", prov.count), p.ok)
                        } else {
                            ("Falta".to_string(), p.warn)
                        };
                        ui.horizontal(|ui| {
                            ui.label(
                                RichText::new(prov.name)
                                    .font(FontId::new(tipo::CUERPO, semibold_family()))
                                    .color(p.text),
                            );
                            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                ui.label(
                                    RichText::new(status)
                                        .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                                        .color(color),
                                );
                            });
                        });
                    }
                });

                render_card(ui, p, "Aplicación", |ui| {
                    render_kv_row(
                        ui,
                        p,
                        "Versión",
                        &format!("AudioText Rust v{}", snapshot.version),
                        ("Activa", p.accent),
                    );
                });
            });
        });
    open_import
}

fn render_card(ui: &mut egui::Ui, p: Palette, title: &str, body: impl FnOnce(&mut egui::Ui)) {
    Frame::new()
        .fill(p.surface)
        .stroke(Stroke::new(1.0, p.line))
        .corner_radius(CornerRadius::same(radio::CONTROL))
        .inner_margin(Margin::same(espacio::L as i8))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.spacing_mut().item_spacing.y = espacio::S;
            ui.label(
                RichText::new(title)
                    .font(FontId::new(tipo::PREGUNTA, bold_family()))
                    .color(p.text),
            );
            body(ui);
        });
}

fn render_kv_row(
    ui: &mut egui::Ui,
    p: Palette,
    label: &str,
    value: &str,
    badge: (&str, egui::Color32),
) {
    ui.vertical(|ui| {
        ui.spacing_mut().item_spacing.y = 2.0;
        ui.horizontal(|ui| {
            ui.label(
                RichText::new(label)
                    .font(FontId::new(tipo::ETIQUETA, semibold_family()))
                    .color(p.muted),
            );
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                ui.label(
                    RichText::new(badge.0)
                        .font(FontId::new(tipo::CHICO, semibold_family()))
                        .color(badge.1),
                );
            });
        });
        ui.add(egui::Label::new(RichText::new(value).size(tipo::CUERPO).color(p.text)).wrap());
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn provider_status_reports_presence_without_exposing_values() {
        let mut map = HashMap::new();
        map.insert("DEEPSEEK_API_KEY".into(), "sk-super-secret-value-12345".into());
        map.insert("GROQ_API_KEY".into(), "your_api_key_here".into());
        let statuses = collect_provider_statuses(Some(&map));
        let debug_dump = format!("{statuses:?}");
        assert!(!debug_dump.contains("sk-super-secret"));
        assert_eq!(statuses[0].name, "DeepSeek");
        assert!(statuses[0].present);
        assert!(statuses[0].count >= 1);
    }

    #[test]
    fn data_folder_uses_db_parent_directory() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR"));
        let snap = SettingsSnapshot {
            version: "0.1.0",
            db_path: root.join("auditext.db"),
            db_exists: true,
            index_dir: root.join(".cache/resolver-fts"),
            index_dir_exists: true,
            stt_binary: None,
            stt_model: None,
            stt_error: None,
            dotenv_path: None,
            providers: Vec::new(),
            open_error: None,
        };
        assert_eq!(snap.data_folder(), root);
    }
}
