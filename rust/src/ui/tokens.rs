//! Tokens de diseño replicados de `E:/Auditext/DESIGN.md` y `design/tokens.py`.

use eframe::egui::Color32;

#[allow(dead_code)]
#[derive(Debug, Clone, Copy)]
pub struct Palette {
    pub bg: Color32,
    pub sidebar: Color32,
    pub surface: Color32,
    pub sunken: Color32,
    pub line: Color32,
    pub text: Color32,
    pub muted: Color32,
    pub faint: Color32,
    pub accent: Color32,
    pub accent_hover: Color32,
    pub on_accent: Color32,
    pub danger: Color32,
    pub warn: Color32,
    pub ok: Color32,
    pub sel: Color32,
}

pub const OSCURO: Palette = Palette {
    bg: Color32::from_rgb(0x12, 0x13, 0x16),
    sidebar: Color32::from_rgb(0x0E, 0x0F, 0x11),
    surface: Color32::from_rgb(0x1A, 0x1B, 0x1F),
    sunken: Color32::from_rgb(0x0F, 0x10, 0x12),
    line: Color32::from_rgb(0x2B, 0x2D, 0x33),
    text: Color32::from_rgb(0xEC, 0xED, 0xEF),
    muted: Color32::from_rgb(0xA3, 0xA6, 0xAD),
    faint: Color32::from_rgb(0x8A, 0x8D, 0x95),
    accent: Color32::from_rgb(0x3D, 0xB5, 0x8C),
    accent_hover: Color32::from_rgb(0x52, 0xC7, 0x9D),
    on_accent: Color32::from_rgb(0x07, 0x14, 0x0F),
    danger: Color32::from_rgb(0xF2, 0x66, 0x6F),
    warn: Color32::from_rgb(0xE4, 0xA9, 0x4B),
    ok: Color32::from_rgb(0x3D, 0xB5, 0x8C),
    sel: Color32::from_rgb(0x1E, 0x2A, 0x26),
};

#[allow(dead_code)]
pub const CLARO: Palette = Palette {
    bg: Color32::from_rgb(0xF5, 0xF5, 0xF2),
    sidebar: Color32::from_rgb(0xEC, 0xEC, 0xE8),
    surface: Color32::from_rgb(0xFF, 0xFF, 0xFF),
    sunken: Color32::from_rgb(0xEF, 0xEF, 0xEB),
    line: Color32::from_rgb(0xD9, 0xD9, 0xD3),
    text: Color32::from_rgb(0x18, 0x19, 0x1C),
    muted: Color32::from_rgb(0x51, 0x54, 0x5B),
    faint: Color32::from_rgb(0x62, 0x65, 0x6C),
    accent: Color32::from_rgb(0x17, 0x77, 0x5A),
    accent_hover: Color32::from_rgb(0x10, 0x62, 0x4A),
    on_accent: Color32::from_rgb(0xFF, 0xFF, 0xFF),
    danger: Color32::from_rgb(0xB4, 0x23, 0x32),
    warn: Color32::from_rgb(0x8A, 0x5A, 0x00),
    ok: Color32::from_rgb(0x17, 0x77, 0x5A),
    sel: Color32::from_rgb(0xDC, 0xED, 0xE6),
};

pub mod espacio {
    pub const XS: f32 = 4.0;
    pub const S: f32 = 8.0;
    pub const M: f32 = 12.0;
    pub const L: f32 = 16.0;
    pub const XL: f32 = 24.0;
}

pub mod radio {
    pub const CONTROL: u8 = 6;
    pub const PANEL: u8 = 0;
}

pub mod tipo {
    pub const DISPLAY: f32 = 22.0;
    pub const TITULO: f32 = 17.0;
    pub const PREGUNTA: f32 = 16.0;
    pub const CUERPO: f32 = 14.0;
    pub const ETIQUETA: f32 = 12.0;
    pub const CHICO: f32 = 11.5;
}

pub const MIN_WINDOW_SIZE: [f32; 2] = [1024.0, 640.0];
pub const DEFAULT_WINDOW_SIZE: [f32; 2] = [1366.0, 768.0];

#[cfg(test)]
mod tests {
    use super::*;

    fn linearize(channel: u8) -> f64 {
        let v = f64::from(channel) / 255.0;
        if v <= 0.03928 {
            v / 12.92
        } else {
            ((v + 0.055) / 1.055).powf(2.4)
        }
    }

    fn luminance(color: Color32) -> f64 {
        0.2126 * linearize(color.r())
            + 0.7152 * linearize(color.g())
            + 0.0722 * linearize(color.b())
    }

    fn contrast_ratio(a: Color32, b: Color32) -> f64 {
        let (hi, lo) = if luminance(a) >= luminance(b) {
            (luminance(a), luminance(b))
        } else {
            (luminance(b), luminance(a))
        };
        (hi + 0.05) / (lo + 0.05)
    }

    #[test]
    fn wcag_contrast_matches_design_tokens() {
        for palette in [OSCURO, CLARO] {
            let pairs = [
                (palette.text, palette.bg),
                (palette.text, palette.surface),
                (palette.muted, palette.bg),
                (palette.muted, palette.surface),
                (palette.faint, palette.bg),
                (palette.faint, palette.surface),
                (palette.accent, palette.bg),
                (palette.accent, palette.surface),
                (palette.on_accent, palette.accent),
                (palette.danger, palette.bg),
                (palette.warn, palette.bg),
                (palette.text, palette.sunken),
                (palette.muted, palette.sunken),
            ];
            for (fg, bg) in pairs {
                assert!(
                    contrast_ratio(fg, bg) >= 4.5,
                    "contraste insuficiente: {:?} sobre {:?}",
                    fg,
                    bg
                );
            }
        }
    }
}
