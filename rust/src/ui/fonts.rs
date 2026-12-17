//! Registro de tipografías semibold/bold en el contexto egui.

use std::fs;
use std::path::Path;
use std::sync::Arc;

use eframe::egui::{self, FontData, FontDefinitions, FontFamily};

pub const FAMILY_SEMIBOLD: &str = "SegoeSemibold";
pub const FAMILY_BOLD: &str = "SegoeBold";

const WINDOWS_FONTS_DIR: &str = "C:/Windows/Fonts";

pub fn semibold_family() -> FontFamily {
    FontFamily::Name(FAMILY_SEMIBOLD.into())
}

pub fn bold_family() -> FontFamily {
    FontFamily::Name(FAMILY_BOLD.into())
}

/// Registra Segoe UI (Regular, Semibold y Bold) desde `C:/Windows/Fonts` si existen,
/// preservando las fuentes embebidas de egui como respaldo para símbolos Unicode.
pub fn install_fonts(ctx: &egui::Context) {
    let mut defs = FontDefinitions::default();
    let base_proportional = defs
        .families
        .get(&FontFamily::Proportional)
        .cloned()
        .unwrap_or_default();

    let regular_loaded = try_insert_font(&mut defs, "segoe_regular", "segoeui.ttf");
    let semibold_loaded = try_insert_font(&mut defs, "segoe_semibold", "seguisb.ttf");
    let bold_loaded = try_insert_font(&mut defs, "segoe_bold", "segoeuib.ttf");

    if regular_loaded {
        defs.families
            .entry(FontFamily::Proportional)
            .or_default()
            .insert(0, "segoe_regular".into());
    }

    let mut semibold_chain = Vec::with_capacity(base_proportional.len() + 2);
    if semibold_loaded {
        semibold_chain.push("segoe_semibold".to_owned());
    }
    if regular_loaded {
        semibold_chain.push("segoe_regular".to_owned());
    }
    semibold_chain.extend(base_proportional.iter().cloned());
    defs.families.insert(semibold_family(), semibold_chain);

    let mut bold_chain = Vec::with_capacity(base_proportional.len() + 3);
    if bold_loaded {
        bold_chain.push("segoe_bold".to_owned());
    }
    if semibold_loaded {
        bold_chain.push("segoe_semibold".to_owned());
    }
    if regular_loaded {
        bold_chain.push("segoe_regular".to_owned());
    }
    bold_chain.extend(base_proportional);
    defs.families.insert(bold_family(), bold_chain);

    ctx.set_fonts(defs);
}

fn try_insert_font(defs: &mut FontDefinitions, key: &str, filename: &str) -> bool {
    let path = Path::new(WINDOWS_FONTS_DIR).join(filename);
    let Ok(bytes) = fs::read(path) else {
        return false;
    };
    defs.font_data
        .insert(key.to_owned(), Arc::new(FontData::from_owned(bytes)));
    true
}
