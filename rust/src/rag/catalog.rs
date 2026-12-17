//! Descubrimiento de índices SQLite locales por perfil y selección de materia.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::time::Duration;

use rusqlite::{Connection, OpenFlags};

use super::lexical::{Passage, retrieve_lexical};
use super::tokenize::select_context;
use super::{MaterialRetriever, RagError};

pub const DEFAULT_PROFILE: &str = "default";
pub const IA_ID: &str = "03801fa9-e1e9-4d82-9737-8bf7f6f4f23f";
pub const NUMERICAL_ID: &str = "6a89256e-fdcb-4ad9-ab73-bc68787434f8";
pub const PROJECTS_ID: &str = "02e4c21b-b324-4b5d-8f33-04fc9f6a74a2";

const LOCAL_SUBJECTS: &[(&str, &str)] = &[
    (IA_ID, "Inteligencia Artificial"),
    (NUMERICAL_ID, "Modelización Numérica"),
    (PROJECTS_ID, "ADMINISTRACION DE PROYECTOS"),
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SubjectRef {
    pub id: String,
    pub title: String,
}

pub(crate) fn is_canonical_uuid(value: &str) -> bool {
    let bytes = value.as_bytes();
    if bytes.len() != 36 {
        return false;
    }
    for (idx, &b) in bytes.iter().enumerate() {
        if matches!(idx, 8 | 13 | 18 | 23) {
            if b != b'-' {
                return false;
            }
        } else if !matches!(b, b'0'..=b'9' | b'a'..=b'f') {
            return false;
        }
    }
    true
}

fn hex_encode_lower(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 0x0f) as usize] as char);
    }
    out
}

#[cfg(test)]
fn hex_decode(hex: &str) -> Option<Vec<u8>> {
    let bytes = hex.as_bytes();
    if !bytes.len().is_multiple_of(2) {
        return None;
    }
    let nibble = |b: u8| -> Option<u8> {
        match b {
            b'0'..=b'9' => Some(b - b'0'),
            b'a'..=b'f' => Some(b - b'a' + 10),
            b'A'..=b'F' => Some(b - b'A' + 10),
            _ => None,
        }
    };
    let mut out = Vec::with_capacity(bytes.len() / 2);
    for pair in bytes.chunks_exact(2) {
        out.push((nibble(pair[0])? << 4) | nibble(pair[1])?);
    }
    Some(out)
}

fn profile_namespace(profile: &str) -> String {
    if profile == DEFAULT_PROFILE {
        DEFAULT_PROFILE.to_string()
    } else {
        format!("p-{}", hex_encode_lower(profile.as_bytes()))
    }
}

pub fn default_index_root() -> PathBuf {
    default_index_root_with(
        crate::paths::data_home().ok(),
        std::env::var("AUDITEXT_RESOLVER_INDEX_DIR").ok().as_deref(),
    )
}

pub(crate) fn default_index_root_with(home: Option<&Path>, explicit: Option<&str>) -> PathBuf {
    if let Some(dir) = explicit.map(str::trim).filter(|s| !s.is_empty()) {
        return PathBuf::from(dir);
    }
    let home = home.unwrap_or_else(|| Path::new(""));
    let portable = home.join("resolver-fts");
    if portable.is_dir() {
        portable
    } else {
        home.join(".cache/resolver-fts")
    }
}

pub fn index_path(profile: &str, notebook_id: &str, root: Option<&Path>) -> Option<PathBuf> {
    if profile.is_empty() || !is_canonical_uuid(notebook_id) {
        return None;
    }
    let base = root.map(PathBuf::from).unwrap_or_else(default_index_root);
    Some(
        base.join(profile_namespace(profile))
            .join(format!("{notebook_id}.sqlite3")),
    )
}

pub fn open_index_readonly(path: &Path) -> rusqlite::Result<Connection> {
    let conn = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )?;
    conn.busy_timeout(Duration::from_millis(50))?;
    Ok(conn)
}

pub fn local_subjects(profile: &str, root: Option<&Path>) -> Vec<SubjectRef> {
    let Some(anchor) = index_path(profile, IA_ID, root) else {
        return Vec::new();
    };
    let Some(dir) = anchor.parent() else {
        return Vec::new();
    };
    let catalog = dir.join("catalog.sqlite3");
    let mut registered: HashMap<String, SubjectRef> = HashMap::new();
    if catalog.is_file()
        && let Ok(conn) = open_index_readonly(&catalog)
        && let Ok(mut stmt) = conn.prepare("SELECT id, title FROM notebook")
        && let Ok(rows) = stmt.query_map([], |row| {
            Ok(SubjectRef {
                id: row.get(0)?,
                title: row.get(1)?,
            })
        })
    {
        for ref_item in rows.flatten() {
            registered.insert(ref_item.id.clone(), ref_item);
        }
    }

    let mut subjects = Vec::new();
    if profile == DEFAULT_PROFILE {
        for &(id, title) in LOCAL_SUBJECTS {
            if let Some(found) = registered.remove(id) {
                subjects.push(found);
            } else if dir.join(format!("{id}.sqlite3")).is_file() {
                subjects.push(SubjectRef {
                    id: id.to_string(),
                    title: title.to_string(),
                });
            }
        }
    }
    let mut extra: Vec<SubjectRef> = registered.into_values().collect();
    extra.sort_by(|a, b| {
        a.title
            .to_lowercase()
            .cmp(&b.title.to_lowercase())
            .then_with(|| a.id.cmp(&b.id))
    });
    subjects.extend(extra);
    subjects
}

pub fn resolve_initial_subject<'a>(subjects: &'a [SubjectRef], saved_id: Option<&str>) -> Option<&'a SubjectRef> {
    saved_id
        .and_then(|id| subjects.iter().find(|subject| subject.id == id))
        .or_else(|| subjects.iter().find(|subject| subject.id == IA_ID))
        .or_else(|| subjects.first())
}

pub fn load_subject_material(subject: &SubjectRef, root: &Path) -> Result<SqliteMaterial, RagError> {
    let mut material = SqliteMaterial::from_scope(DEFAULT_PROFILE, &subject.id, Some(root), "")?;
    let conn = open_index_readonly(&material.index)?;
    conn.prepare("SELECT rowid FROM chunk_fts LIMIT 0")?;
    material.title.clone_from(&subject.title);
    Ok(material)
}

#[cfg(test)]
pub fn local_profiles(root: Option<&Path>) -> Vec<String> {
    let base = root.map(PathBuf::from).unwrap_or_else(default_index_root);
    let mut profiles = vec![DEFAULT_PROFILE.to_string()];
    let Ok(entries) = std::fs::read_dir(&base) else {
        return profiles;
    };
    let mut dirs: Vec<String> = entries
        .flatten()
        .filter_map(|entry| {
            let name = entry.file_name().into_string().ok()?;
            if name.starts_with("p-") && entry.path().join("catalog.sqlite3").is_file() {
                Some(name)
            } else {
                None
            }
        })
        .collect();
    dirs.sort();
    for namespace in dirs {
        let Some(bytes) = hex_decode(&namespace[2..]) else {
            continue;
        };
        let Ok(profile) = String::from_utf8(bytes) else {
            continue;
        };
        if !profile.is_empty() && namespace == profile_namespace(&profile) {
            profiles.push(profile);
        }
    }
    profiles
}

#[derive(Debug, Clone)]
pub struct SqliteMaterial {
    pub index: PathBuf,
    pub fallback: String,
    pub written: String,
    pub guide: String,
    pub title: String,
}

impl SqliteMaterial {
    pub fn new(index: PathBuf, fallback: impl Into<String>) -> Self {
        Self {
            index,
            fallback: fallback.into(),
            written: String::new(),
            guide: String::new(),
            title: String::new(),
        }
    }

    pub fn from_scope(
        profile: &str,
        notebook_id: &str,
        root: Option<&Path>,
        fallback: impl Into<String>,
    ) -> Result<Self, RagError> {
        let path = index_path(profile, notebook_id, root).ok_or(RagError::InvalidScope)?;
        Ok(Self::new(path, fallback))
    }

    pub fn retrieve_passages(
        &self,
        question: &str,
        budget: usize,
    ) -> Result<Vec<Passage>, RagError> {
        let conn = open_index_readonly(&self.index)?;
        conn.execute_batch("BEGIN")?;
        let result = retrieve_lexical(&conn, question, budget);
        let _ = conn.execute_batch("COMMIT");
        Ok(result?)
    }
}

impl MaterialRetriever for SqliteMaterial {
    fn retrieve(&self, question: &str, budget: usize) -> String {
        if budget == 0 {
            return String::new();
        }
        let passage_budget = if self.written.is_empty() {
            budget
        } else {
            budget / 2
        };
        let mut result = select_context(self.guide.trim(), question, passage_budget);
        if result.is_empty() {
            let Ok(passages) = self.retrieve_passages(question, passage_budget) else {
                return String::new();
            };
            if passages.is_empty() {
                return String::new();
            }
            result = passages
                .into_iter()
                .map(|p| p.text)
                .collect::<Vec<_>>()
                .join("\n\n");
        }
        if !self.written.is_empty() {
            let remaining = budget.saturating_sub(result.chars().count() + 2);
            let tail: String = select_context(&self.written, question, remaining)
                .chars()
                .take(remaining)
                .collect();
            result.push_str("\n\n");
            result.push_str(&tail);
        }
        result
    }

    fn fallback(&self) -> &str {
        &self.fallback
    }
}
