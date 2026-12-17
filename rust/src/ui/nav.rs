//! Barra lateral y enrutador de pantallas del shell multipantalla de Auditext.

use eframe::egui::{
    self, Align, Button, CornerRadius, FontId, Frame, Layout, Margin, RichText, Stroke, Vec2,
};

use super::fonts::{bold_family, semibold_family};
use super::tokens::{Palette, espacio, radio, tipo};

pub const SIDEBAR_EXPANDED_WIDTH: f32 = 192.0;
pub const SIDEBAR_COLLAPSED_WIDTH: f32 = 56.0;
// A 125% en Windows, una ventana de 1147 px equivale a ~918 pt lógicos:
// mantener la barra expandida para que se vean los nombres de pantallas.
pub const SIDEBAR_AUTO_COLLAPSE_WIDTH: f32 = 860.0;
#[cfg(test)]
const PYTHON_ONLY_TOOLTIP: &str = "Todavía en la app de Python";

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Screen {
    Archivos,
    #[default]
    Resolver,
    Entrevista,
    EnVivo,
    Microfono,
    Diligencia,
    Historial,
    Ajustes,
}

impl Screen {
    pub fn from_cli(value: &str) -> Option<Self> {
        match value.trim().to_ascii_lowercase().as_str() {
            "archivos" => Some(Self::Archivos),
            "entrevista" => Some(Self::Entrevista),
            "resolver" => Some(Self::Resolver),
            "envivo" => Some(Self::EnVivo),
            "microfono" | "micrófono" => Some(Self::Microfono),
            "diligencia" => Some(Self::Diligencia),
            "historial" => Some(Self::Historial),
            "ajustes" => Some(Self::Ajustes),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct NavItem {
    pub id: &'static str,
    pub short: &'static str,
    pub label: &'static str,
    pub tooltip: &'static str,
    pub screen: Option<Screen>,
    pub bottom: bool,
}

pub const NAV_ITEMS: &[NavItem] = &[
    NavItem {
        id: "archivos",
        short: "AR",
        label: "Archivos",
        tooltip: "Seleccioná uno o más audios y convertilos en texto offline.",
        screen: Some(Screen::Archivos),
        bottom: false,
    },
    NavItem {
        id: "envivo",
        short: "EV",
        label: "En vivo",
        tooltip: "Transcribí el audio del sistema en tiempo real.",
        screen: Some(Screen::EnVivo),
        bottom: false,
    },
    NavItem {
        id: "entrevista",
        short: "EN",
        label: "Entrevista",
        tooltip: "Prepará una entrevista, recibí sugerencias en vivo o practicá con IA.",
        screen: Some(Screen::Entrevista),
        bottom: false,
    },
    NavItem {
        id: "resolver",
        short: "RE",
        label: "Resolver",
        tooltip: "Resolvé preguntas, prepará un examen oral o practicá oralmente con profesor IA según tu material.",
        screen: Some(Screen::Resolver),
        bottom: false,
    },
    NavItem {
        id: "microfono",
        short: "MC",
        label: "Probar micrófono",
        tooltip: "Comprobá señal, reproducción y transcripción de tu micrófono.",
        screen: Some(Screen::Microfono),
        bottom: false,
    },
    NavItem {
        id: "diligencia",
        short: "DL",
        label: "Diligencia",
        tooltip: "Clasificá audios B-*, transcribí turnos A/B y exportá el informe Word.",
        screen: Some(Screen::Diligencia),
        bottom: false,
    },
    NavItem {
        id: "historial",
        short: "HI",
        label: "Historial",
        tooltip: "Revisá, buscá y exportá tus transcripciones guardadas.",
        screen: Some(Screen::Historial),
        bottom: false,
    },
    NavItem {
        id: "ajustes",
        short: "AJ",
        label: "Ajustes",
        tooltip: "Configuración de la app: base de datos, modelo, carpetas.",
        screen: Some(Screen::Ajustes),
        bottom: true,
    },
];

#[derive(Debug, Default)]
pub struct SidebarState {
    manual_collapsed: Option<bool>,
}

impl SidebarState {
    pub fn is_collapsed(&self, screen_w: f32) -> bool {
        self.manual_collapsed
            .unwrap_or(screen_w < SIDEBAR_AUTO_COLLAPSE_WIDTH)
    }

    pub fn toggle(&mut self, screen_w: f32) {
        let current = self.is_collapsed(screen_w);
        self.manual_collapsed = Some(!current);
    }
}

pub fn render_sidebar(
    ctx: &egui::Context,
    p: Palette,
    active: &mut Screen,
    sidebar: &mut SidebarState,
) {
    let screen_w = ctx.screen_rect().width();
    let collapsed = sidebar.is_collapsed(screen_w);
    let width = if collapsed {
        SIDEBAR_COLLAPSED_WIDTH
    } else {
        SIDEBAR_EXPANDED_WIDTH
    };
    let pad_x = if collapsed { espacio::S as i8 } else { espacio::M as i8 };

    egui::SidePanel::left("auditext_sidebar")
        .exact_width(width)
        .resizable(false)
        .show_separator_line(false)
        .frame(
            Frame::new()
                .fill(p.sidebar)
                .stroke(Stroke::NONE)
                .inner_margin(Margin::symmetric(pad_x, espacio::M as i8)),
        )
        .show(ctx, |ui| {
            ui.spacing_mut().item_spacing.y = espacio::XS;

            render_brand_row(ui, p, collapsed, screen_w, sidebar);
            ui.add_space(espacio::M);

            for item in NAV_ITEMS.iter().filter(|item| !item.bottom) {
                render_nav_button(ui, p, item, collapsed, active);
            }

            ui.with_layout(Layout::bottom_up(Align::Min), |ui| {
                for item in NAV_ITEMS.iter().filter(|item| item.bottom) {
                    render_nav_button(ui, p, item, collapsed, active);
                }
            });
        });

    let rect = ctx.screen_rect();
    ctx.layer_painter(egui::LayerId::new(
        egui::Order::Middle,
        egui::Id::new("sidebar_divider"),
    ))
    .vline(rect.left() + width, rect.y_range(), Stroke::new(1.0, p.line));
}

fn render_brand_row(
    ui: &mut egui::Ui,
    p: Palette,
    collapsed: bool,
    screen_w: f32,
    sidebar: &mut SidebarState,
) {
    let toggle_label = if collapsed { ">>" } else { "<<" };
    let toggle_tip = if collapsed {
        "Expandir barra lateral"
    } else {
        "Colapsar barra lateral"
    };
    let toggle_btn = Button::new(
        RichText::new(toggle_label)
            .font(FontId::new(tipo::CHICO, semibold_family()))
            .color(p.muted),
    )
    .fill(egui::Color32::TRANSPARENT)
    .stroke(Stroke::NONE)
    .corner_radius(CornerRadius::same(radio::CONTROL))
    .min_size(Vec2::new(32.0, 28.0));

    if collapsed {
        ui.allocate_ui_with_layout(
            Vec2::new(ui.available_width(), 32.0),
            Layout::top_down(Align::Center),
            |ui| {
                if ui.add(toggle_btn).on_hover_text(toggle_tip).clicked() {
                    sidebar.toggle(screen_w);
                }
            },
        );
    } else {
        ui.allocate_ui(Vec2::new(ui.available_width(), 32.0), |ui| {
            ui.horizontal_centered(|ui| {
                ui.label(
                    RichText::new("AudioText")
                        .font(FontId::new(19.0, bold_family()))
                        .color(p.accent),
                );
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if ui.add(toggle_btn).on_hover_text(toggle_tip).clicked() {
                        sidebar.toggle(screen_w);
                    }
                });
            });
        });
    }
}

fn render_nav_button(
    ui: &mut egui::Ui,
    p: Palette,
    item: &NavItem,
    collapsed: bool,
    active: &mut Screen,
) {
    let is_active = item.screen == Some(*active);
    let enabled = item.screen.is_some();
    let text_color = if is_active {
        p.text
    } else if enabled {
        p.muted
    } else {
        p.faint
    };
    let fill = if is_active {
        p.sel
    } else {
        egui::Color32::TRANSPARENT
    };
    let stroke = if is_active {
        Stroke::new(1.0, p.accent)
    } else {
        Stroke::NONE
    };
    let caption = if collapsed { item.short } else { item.label };
    let family = if is_active {
        semibold_family()
    } else {
        egui::FontFamily::Proportional
    };
    let font_size = if collapsed { tipo::CHICO } else { 13.0 };
    let button_w = ui.available_width().max(36.0);

    let mut btn = Button::new(
        RichText::new(caption)
            .font(FontId::new(font_size, family))
            .color(text_color),
    )
    .fill(fill)
    .stroke(stroke)
    .corner_radius(CornerRadius::same(radio::CONTROL))
    .min_size(Vec2::new(button_w, 34.0));

    if !collapsed {
        btn = btn.wrap_mode(egui::TextWrapMode::Truncate);
    }

    let response = ui.add_enabled(enabled, btn);
    if enabled {
        let response = response.on_hover_text(item.tooltip);
        if response.clicked()
            && let Some(target) = item.screen
        {
            *active = target;
        }
    } else {
        response.on_disabled_hover_text(item.tooltip);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nav_items_match_python_sidebar_order_and_tooltips() {
        let ids: Vec<&str> = NAV_ITEMS.iter().map(|i| i.id).collect();
        assert_eq!(
            ids,
            vec![
                "archivos",
                "envivo",
                "entrevista",
                "resolver",
                "microfono",
                "diligencia",
                "historial",
                "ajustes",
            ]
        );
        for item in NAV_ITEMS {
            if item.screen.is_none() {
                assert_eq!(item.tooltip, PYTHON_ONLY_TOOLTIP);
            }
        }
        assert_eq!(NAV_ITEMS[0].screen, Some(Screen::Archivos));
        assert_eq!(NAV_ITEMS[1].screen, Some(Screen::EnVivo));
        assert_eq!(NAV_ITEMS[3].screen, Some(Screen::Resolver));
        assert_eq!(NAV_ITEMS[4].screen, Some(Screen::Microfono));
        assert_eq!(NAV_ITEMS[5].screen, Some(Screen::Diligencia));
        assert_eq!(NAV_ITEMS[6].screen, Some(Screen::Historial));
        assert_eq!(NAV_ITEMS[7].screen, Some(Screen::Ajustes));
        assert!(NAV_ITEMS[7].bottom);
    }

    #[test]
    fn cli_screen_parser_handles_known_and_unknown_values() {
        assert_eq!(Screen::from_cli("archivos"), Some(Screen::Archivos));
        assert_eq!(Screen::from_cli("resolver"), Some(Screen::Resolver));
        assert_eq!(Screen::from_cli("envivo"), Some(Screen::EnVivo));
        assert_eq!(Screen::from_cli("microfono"), Some(Screen::Microfono));
        assert_eq!(Screen::from_cli("diligencia"), Some(Screen::Diligencia));
        assert_eq!(Screen::from_cli("historial"), Some(Screen::Historial));
        assert_eq!(Screen::from_cli("AJUSTES"), Some(Screen::Ajustes));
        assert_eq!(Screen::from_cli("desconocida"), None);
    }

    #[test]
    fn sidebar_auto_collapses_below_threshold_and_toggles() {
        let mut state = SidebarState::default();
        assert!(state.is_collapsed(800.0));
        assert!(!state.is_collapsed(917.6));
        assert!(!state.is_collapsed(1366.0));
        state.toggle(800.0);
        assert!(!state.is_collapsed(800.0));
        state.toggle(800.0);
        assert!(state.is_collapsed(800.0));
    }
}
