//! Pruebas de tokenización, catálogo y recuperación léxica RAG.

use std::path::{Path, PathBuf};

use rusqlite::Connection;
use serde::Deserialize;

use super::catalog::{
    DEFAULT_PROFILE, IA_ID, NUMERICAL_ID, PROJECTS_ID, SqliteMaterial, SubjectRef,
    default_index_root_with, index_path, local_profiles, local_subjects, open_index_readonly,
};
use super::lexical::retrieve_lexical;
use super::tokenize::{select_context, tokenize};
use super::{MaterialRetriever, resolve_prompt_context};

const FTS_SCHEMA: &str = r"
CREATE TABLE source(
    id TEXT PRIMARY KEY, metadata TEXT NOT NULL, state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, error TEXT, chars INTEGER
);
CREATE TABLE chunk(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL REFERENCES source(id),
    ordinal INTEGER NOT NULL,
    text TEXT NOT NULL,
    UNIQUE(source_id, ordinal)
);
CREATE VIRTUAL TABLE chunk_fts USING fts5(
    text, content='chunk', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER chunk_insert AFTER INSERT ON chunk BEGIN
    INSERT INTO chunk_fts(rowid, text) VALUES (new.id, new.text);
END;
";

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "auditext_rag_test_{name}_{}",
        std::process::id()
    ));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).expect("create temp dir");
    dir
}

fn create_sample_db(path: &Path, rows: &[(i64, &str, i64, &str)]) {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).expect("create parent");
    }
    let conn = Connection::open(path).expect("open db");
    conn.execute_batch(FTS_SCHEMA).expect("schema");
    for &(id, source, ordinal, text) in rows {
        conn.execute(
            "INSERT OR IGNORE INTO source VALUES (?1, '{}', 'ok', 1, NULL, ?2)",
            rusqlite::params![source, text.chars().count() as i64],
        )
        .expect("insert source");
        conn.execute(
            "INSERT INTO chunk(id, source_id, ordinal, text) VALUES (?1, ?2, ?3, ?4)",
            rusqlite::params![id, source, ordinal, text],
        )
        .expect("insert chunk");
    }
}

#[test]
fn tokenize_matches_python_normalization_and_stopwords() {
    assert_eq!(tokenize("¿Qué es una función de utilidad?"), vec!["funcion", "utilidad"]);
    assert_eq!(tokenize("¿Qué mide la métrica F1?"), vec!["mide", "metrica"]);
    assert_eq!(tokenize("también tiene overfitting"), vec!["tambien", "overfitting"]);
    assert_eq!(tokenize("a de la en el y o"), Vec::<String>::new());
}

#[test]
fn index_path_isolates_profiles_and_rejects_non_canonical_uuid() {
    let root = temp_dir("scope");
    let lower = index_path(DEFAULT_PROFILE, IA_ID, Some(&root)).expect("default path");
    let upper = index_path("DEFAULT", IA_ID, Some(&root)).expect("upper profile path");
    assert_ne!(lower, upper);
    assert!(lower.ends_with(format!("default/{IA_ID}.sqlite3")));
    assert!(upper.to_string_lossy().contains("p-44454641554c54"));
    assert!(index_path(DEFAULT_PROFILE, &IA_ID.to_uppercase(), Some(&root)).is_none());
    assert!(index_path("", IA_ID, Some(&root)).is_none());
    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn default_index_root_prefers_override_then_portable_layout_then_cache() {
    let home = temp_dir("index_root");
    let cached = home.join(".cache/resolver-fts");
    std::fs::create_dir_all(&cached).unwrap();
    assert_eq!(default_index_root_with(Some(&home), None), cached);
    let portable = home.join("resolver-fts");
    std::fs::create_dir_all(&portable).unwrap();
    assert_eq!(default_index_root_with(Some(&home), None), portable);
    assert_eq!(default_index_root_with(Some(&home), Some("X:/custom")), PathBuf::from("X:/custom"));
    std::fs::remove_dir_all(home).unwrap();
}

#[test]
fn local_subjects_and_profiles_read_catalog_and_defaults() {
    let root = temp_dir("catalog");
    let ia_path = index_path(DEFAULT_PROFILE, IA_ID, Some(&root)).unwrap();
    let num_path = index_path(DEFAULT_PROFILE, NUMERICAL_ID, Some(&root)).unwrap();
    create_sample_db(&ia_path, &[(1, "s1", 1, "agente racional")]);
    create_sample_db(&num_path, &[(1, "s1", 1, "bisección")]);

    let subjects = local_subjects(DEFAULT_PROFILE, Some(&root));
    assert_eq!(
        subjects,
        vec![
            SubjectRef {
                id: IA_ID.to_string(),
                title: "Inteligencia Artificial".to_string(),
            },
            SubjectRef {
                id: NUMERICAL_ID.to_string(),
                title: "Modelización Numérica".to_string(),
            },
        ]
    );
    assert!(local_subjects("DEFAULT", Some(&root)).is_empty());

    let alt_anchor = index_path("Facultad", PROJECTS_ID, Some(&root)).unwrap();
    let alt_dir = alt_anchor.parent().unwrap();
    std::fs::create_dir_all(alt_dir).unwrap();
    let cat = Connection::open(alt_dir.join("catalog.sqlite3")).unwrap();
    cat.execute(
        "CREATE TABLE notebook (id TEXT PRIMARY KEY, title TEXT NOT NULL)",
        [],
    )
    .unwrap();
    cat.execute(
        "INSERT INTO notebook(id, title) VALUES (?1, ?2)",
        rusqlite::params![PROJECTS_ID, "Proyectos Alt"],
    )
    .unwrap();
    drop(cat);

    assert_eq!(local_profiles(Some(&root)), vec!["default", "Facultad"]);
    assert_eq!(
        local_subjects("Facultad", Some(&root)),
        vec![SubjectRef {
            id: PROJECTS_ID.to_string(),
            title: "Proyectos Alt".to_string(),
        }]
    );
    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn readonly_missing_or_corrupt_index_never_creates_files() {
    let root = temp_dir("readonly");
    let missing = root.join("missing.sqlite3");
    let mat = SqliteMaterial::new(missing.clone(), "respaldo");
    assert_eq!(mat.retrieve("bisección", 1800), "");
    assert!(!missing.exists(), "read-only open must never create db");

    let corrupt = root.join("corrupt.sqlite3");
    std::fs::write(&corrupt, b"not SQLite").unwrap();
    let mat_corrupt = SqliteMaterial::new(corrupt, "");
    assert_eq!(mat_corrupt.retrieve("bisección", 1800), "");
    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn guide_takes_priority_and_written_splits_budget() {
    let root = temp_dir("guide");
    let db = root.join("idx.sqlite3");
    create_sample_db(&db, &[(1, "demo", 1, "Bisección indexada.")]);

    let mut with_guide = SqliteMaterial::new(db.clone(), "Apunte escrito adicional.");
    with_guide.guide = "Guía: bisección.".to_string();
    with_guide.written = "Apunte escrito adicional.".to_string();
    assert_eq!(
        with_guide.retrieve("¿Cómo funciona la bisección?", 1800),
        "Guía: bisección.\n\nApunte escrito adicional."
    );

    let mut empty_guide = SqliteMaterial::new(db, "Apunte escrito adicional.");
    empty_guide.written = "Apunte escrito adicional.".to_string();
    assert_eq!(
        empty_guide.retrieve("¿Cómo funciona la bisección?", 1800),
        "Bisección indexada.\n\nApunte escrito adicional."
    );
    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn contrast_pairs_and_prefix_fallback_work() {
    let root = temp_dir("lexical_edges");
    let db = root.join("edges.sqlite3");
    create_sample_db(
        &db,
        &[
            (1, "s1", 1, "Un entorno determinista tiene un único estado siguiente."),
            (2, "s2", 1, "Un entorno no determinista tiene múltiples resultados posibles."),
            (3, "s3", 1, "El algoritmo heurístico estima el costo restante."),
        ],
    );
    let conn = open_index_readonly(&db).unwrap();
    let contrast = retrieve_lexical(&conn, "entorno determinista y no determinista", 1800).unwrap();
    let ids: Vec<i64> = contrast.iter().map(|p| p.id).collect();
    assert_eq!(ids, vec![1, 2]);

    let prefix = retrieve_lexical(&conn, "heurísticas", 1800).unwrap();
    assert_eq!(prefix.len(), 1);
    assert_eq!(prefix[0].id, 3);
    drop(conn);
    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn select_context_ranks_markdown_sections_and_keeps_doc_order() {
    let guide = "# Unidad 1\nIntroducción general sobre historia.\n\n# Unidad 2\nEl descenso del gradiente ajusta pesos en dirección opuesta al gradiente.\n\n# Unidad 3\nÁrboles de decisión y entropía.";
    let picked = select_context(guide, "descenso del gradiente", 110);
    assert!(picked.contains("Unidad 2"));
    assert!(picked.contains("gradiente"));
}

struct FakeRetriever {
    local: String,
    fallback: String,
}

impl MaterialRetriever for FakeRetriever {
    fn retrieve(&self, _question: &str, _budget: usize) -> String {
        self.local.clone()
    }

    fn fallback(&self) -> &str {
        &self.fallback
    }
}

#[test]
fn resolve_prompt_context_uses_injected_trait() {
    let with_local = FakeRetriever {
        local: "Fragmento FTS".to_string(),
        fallback: "Respaldo".to_string(),
    };
    assert_eq!(
        resolve_prompt_context(&with_local, "pregunta", 1800).as_deref(),
        Some("Fragmento FTS")
    );

    let only_fallback = FakeRetriever {
        local: String::new(),
        fallback: "Respaldo útil".to_string(),
    };
    assert_eq!(
        resolve_prompt_context(&only_fallback, "pregunta", 1800).as_deref(),
        Some("Respaldo útil")
    );

    let empty = FakeRetriever {
        local: String::new(),
        fallback: String::new(),
    };
    assert!(resolve_prompt_context(&empty, "pregunta", 1800).is_none());
}

#[derive(Deserialize)]
struct ParityFixture {
    profile: String,
    notebook_id: String,
    budget: usize,
    subjects: Vec<FixtureSubject>,
    cases: Vec<FixtureCase>,
}

#[derive(Deserialize)]
struct FixtureSubject {
    id: String,
    title: String,
}

#[derive(Deserialize)]
struct FixtureCase {
    question: String,
    tokens: Vec<String>,
    budget: usize,
    passages: Vec<FixturePassage>,
    joined: String,
}

#[derive(Deserialize)]
struct FixturePassage {
    id: i64,
    text: String,
}

#[test]
fn parity_against_python_10_real_questions() {
    let fixture_path = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/rag/parity_10_questions.json");
    let home = crate::paths::data_home().expect("definir AUDITEXT_HOME para probar la paridad RAG");
    let index_dir = home.join(".cache/resolver-fts");
    let index_root = index_dir.as_path();
    if !fixture_path.is_file() || !index_root.is_dir() {
        panic!(
            "Missing parity fixture ({}) or index dir ({})",
            fixture_path.display(),
            index_root.display()
        );
    }

    let raw = std::fs::read_to_string(fixture_path).expect("read parity fixture");
    let fixture: ParityFixture = serde_json::from_str(&raw).expect("parse parity fixture");

    let expected_subjects: Vec<SubjectRef> = fixture
        .subjects
        .iter()
        .map(|s| SubjectRef {
            id: s.id.clone(),
            title: s.title.clone(),
        })
        .collect();
    assert_eq!(
        local_subjects(&fixture.profile, Some(index_root)),
        expected_subjects,
        "local_subjects mismatch"
    );

    let material =
        SqliteMaterial::from_scope(&fixture.profile, &fixture.notebook_id, Some(index_root), "")
            .expect("valid scope");

    for case in &fixture.cases {
        assert_eq!(
            tokenize(&case.question),
            case.tokens,
            "tokenize mismatch for '{}'",
            case.question
        );

        let passages = material
            .retrieve_passages(&case.question, case.budget)
            .expect("retrieve_passages");
        let got_ids: Vec<i64> = passages.iter().map(|p| p.id).collect();
        let exp_ids: Vec<i64> = case.passages.iter().map(|p| p.id).collect();
        assert_eq!(
            got_ids, exp_ids,
            "passage id/order mismatch for '{}'",
            case.question
        );

        for (got, exp) in passages.iter().zip(case.passages.iter()) {
            assert_eq!(
                got.text, exp.text,
                "passage text mismatch for '{}' (chunk id {})",
                case.question, exp.id
            );
        }

        let joined = material.retrieve(&case.question, fixture.budget);
        assert_eq!(
            joined, case.joined,
            "joined retrieve mismatch for '{}'",
            case.question
        );
    }
}
