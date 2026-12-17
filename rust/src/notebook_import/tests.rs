//! Pruebas unitarias y de paridad con Python para la importación de NotebookLM.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering};

use diesel::Connection as _;
use diesel::{QueryDsl, QueryableByName, RunQueryDsl};
use diesel::sql_types::Text;
use serde_json::{Value, json};

use crate::rag::catalog::{DEFAULT_PROFILE, index_path, local_subjects, open_index_readonly};
use crate::rag::lexical::retrieve_lexical;

use super::cli::{parse_notebooks_json, parse_profiles_output};
use super::ingest::{
    DEFAULT_PASSAGE_OVERLAP, DEFAULT_PASSAGE_SIZE, canonical_json, ingest_with_pause, passages,
    register_local_subject,
};
use super::{ImportError, ImportProgress, NotebookRef, ProfileRef, SourceError};

const NB_ID: &str = "11111111-2222-3333-4444-555555555555";
const SRC_A: &str = "aaaaaaaa-1111-2222-3333-444444444444";
const SRC_B: &str = "bbbbbbbb-1111-2222-3333-444444444444";
const SRC_C: &str = "cccccccc-1111-2222-3333-444444444444";

fn scratch_dir(name: &str) -> PathBuf {
    let base = std::env::temp_dir().join("auditext-notebook-tests");
    let dir = base.join(format!("{name}_{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).expect("create scratch dir");
    dir
}

#[test]
fn parse_profiles_skips_invalid_and_keeps_valid() {
    let sample = "Available profiles:\n  default: alumno@universidad.edu\n  roto: (invalid)\n  vacio:   \n  posgrado: posgrado@universidad.edu\n";
    let profiles = parse_profiles_output(sample);
    assert_eq!(
        profiles,
        vec![
            ProfileRef { name: "default".into(), email: "alumno@universidad.edu".into() },
            ProfileRef { name: "posgrado".into(), email: "posgrado@universidad.edu".into() },
        ]
    );
    assert_eq!(profiles[0].label(), "alumno@universidad.edu (default)");
}

#[test]
fn parse_notebooks_supports_nested_and_sorts_case_insensitive() {
    let payload = json!({
        "data": {
            "notebooks": [
                {"id": SRC_B, "title": "Sistemas Operativos", "source_count": 12},
                {"notebook_id": SRC_A, "name": "álgebra lineal", "sources_count": "4"},
                {"id": "", "title": "ignorado"}
            ]
        }
    });
    let notebooks = parse_notebooks_json(&payload);
    assert_eq!(notebooks.len(), 2);
    assert_eq!(notebooks[0].id, SRC_B);
    assert_eq!(notebooks[0].label(), "Sistemas Operativos · 12 fuentes");
    assert_eq!(notebooks[1], NotebookRef { id: SRC_A.into(), title: "álgebra lineal".into(), source_count: 4 });
}

#[test]
fn passages_handles_accents_boundaries_and_overlap() {
    let text = "La optimización convexa garantiza mínimo global. ".repeat(40);
    let chunks = passages(&text, DEFAULT_PASSAGE_SIZE, DEFAULT_PASSAGE_OVERLAP);
    assert!(chunks.len() >= 2);
    assert!(chunks.iter().all(|c| !c.is_empty() && c.chars().count() <= DEFAULT_PASSAGE_SIZE));
    assert!(passages("   \n\t  ", 900, 160).is_empty());
}

#[test]
fn canonical_json_matches_python_sort_and_separators() {
    let v = json!({"z": 1, "a": "árbol", "m": [true, null, {"b": 2, "a": 3}]});
    assert_eq!(
        canonical_json(&v),
        "{\"a\": \"árbol\", \"m\": [true, null, {\"a\": 3, \"b\": 2}], \"z\": 1}"
    );
}

#[test]
fn ingest_reuses_retries_retains_prunes_and_cancels() {
    let mut conn = diesel::SqliteConnection::establish(":memory:").expect("in-memory db");
    let cancel = AtomicBool::new(false);
    let list = json!([{"id": SRC_A, "title": "Guía A"}, {"id": SRC_B, "title": "Guía B"}]);
    let mut attempts_b = 0usize;
    let mut progress_events: Vec<ImportProgress> = Vec::new();
    let mut on_progress = |p: ImportProgress| progress_events.push(p);

    let first = ingest_with_pause(
        &mut conn,
        |action, id| match (action, id) {
            ("list", _) => Ok(list.clone()),
            ("content", SRC_A) => Ok(json!({"content": "Contenido inicial de A sobre árboles de decisión."})),
            ("content", SRC_B) => {
                attempts_b += 1;
                if attempts_b < 2 {
                    Err(SourceError::new("timeout 35 s", true))
                } else {
                    Ok(json!({"content": "Contenido de B sobre gradiente descendente."}))
                }
            }
            _ => Err(SourceError::new("desconocido", false)),
        },
        |_| {},
        NB_ID,
        false,
        true,
        &cancel,
        &mut on_progress,
    )
    .expect("first ingest");
    assert_eq!(first.fetched, 2);
    assert_eq!(first.reused, 0);
    assert_eq!(first.failed, 0);
    assert_eq!(first.chunks, 2);
    assert!(progress_events.len() >= 3);

    // Segunda corrida sin refresh reutiliza ambas fuentes.
    let second = ingest_with_pause(
        &mut conn,
        |action, _| match action {
            "list" => Ok(list.clone()),
            _ => panic!("no debería pedir content cuando se reutiliza"),
        },
        |_| {},
        NB_ID,
        false,
        false,
        &cancel,
        &mut |_| {},
    )
    .expect("second ingest");
    assert_eq!(second.reused, 2);
    assert_eq!(second.fetched, 0);

    // Refresh con fallo en SRC_A conserva chars previos (retained=1) y prune borra SRC_B.
    let list_only_a = json!([{"id": SRC_A, "title": "Guía A"}]);
    let third = ingest_with_pause(
        &mut conn,
        |action, _| match action {
            "list" => Ok(list_only_a.clone()),
            "content" => Err(SourceError::new("exit 1: 401", false)),
            _ => unreachable!(),
        },
        |_| {},
        NB_ID,
        true,
        true,
        &cancel,
        &mut |_| {},
    )
    .expect("third ingest");
    assert_eq!(third.failed, 1);
    assert_eq!(third.retained, 1);
    assert_eq!(third.sources, 1);

    // Cancelación en curso corta limpiamente.
    let cancel_mid = AtomicBool::new(false);
    let res = ingest_with_pause(
        &mut conn,
        |action, _| match action {
            "list" => {
                cancel_mid.store(true, Ordering::Relaxed);
                Ok(list.clone())
            }
            _ => unreachable!(),
        },
        |_| {},
        NB_ID,
        true,
        false,
        &cancel_mid,
        &mut |_| {},
    );
    assert!(matches!(res, Err(ImportError::Cancelled)));
}

fn fixture_sources() -> (Value, HashMap<&'static str, String>) {
    let list = json!([
        {"id": SRC_A, "title": "Unidad 1: Búsqueda y Heurísticas", "type": "pdf"},
        {"id": SRC_B, "title": "Unidad 2: Aprendizaje Supervisado y No Supervisado", "type": "pdf"},
        {"id": SRC_C, "title": "Unidad 3: Redes Neuronales y Regularización", "type": "text"}
    ]);
    let long_a = format!(
        "{}\n\n{}",
        "La búsqueda informada utiliza una función heurística h(n) para estimar el costo hasta la meta. El algoritmo A* combina g(n) y h(n); si la heurística es admisible y consistente, garantiza optimalidad en grafos finitos. ".repeat(8),
        "En contraste, la búsqueda no informada como BFS o DFS recorre el árbol de estados sin conocimiento del dominio. El descenso de colina puede quedar atrapado en óptimos locales o mesetas."
    );
    let long_b = "El aprendizaje supervisado entrena con pares entrada-salida etiquetados para regresión y clasificación, evaluando métricas como precisión, exhaustividad y F1-score en conjuntos desbalanceados. El aprendizaje no supervisado agrupa datos sin etiquetas mediante k-means, clustering jerárquico o reducción dimensional con PCA. La validación cruzada k-fold evita fugas de datos y estima el error de generalización.".to_string();
    let long_c = "El descenso del gradiente estocástico actualiza los pesos mediante retropropagación del error. Para prevenir el sobreajuste (overfitting) se emplean regularización L2, dropout y parada temprana (early stopping) sobre el conjunto de validación.".to_string();
    let mut contents = HashMap::new();
    contents.insert(SRC_A, long_a);
    contents.insert(SRC_B, long_b);
    contents.insert(SRC_C, long_c);
    (list, contents)
}

#[derive(QueryableByName)]
struct SchemaRow {
    #[diesel(sql_type = Text)]
    kind: String,
    #[diesel(sql_type = Text)]
    name: String,
}

fn dump_schema(conn: &mut diesel::SqliteConnection) -> Vec<(String, String)> {
    diesel::sql_query(
        "SELECT type AS kind, name FROM sqlite_master
         WHERE name NOT LIKE 'sqlite_%' AND name NOT LIKE 'chunk_fts_%'
         ORDER BY kind, name",
    )
    .load::<SchemaRow>(conn)
    .expect("schema query")
    .into_iter()
    .map(|row| (row.kind, row.name))
    .collect()
}

type SourceRow = (String, String, String, i64, Option<String>, Option<i64>);

fn dump_sources(conn: &mut diesel::SqliteConnection) -> Vec<SourceRow> {
    use crate::db::schema::source;
    source::table
        .order(source::id)
        .select((
            source::id,
            source::metadata,
            source::state,
            source::attempts,
            source::error,
            source::chars,
        ))
        .load(conn)
        .expect("source query")
}

fn dump_chunks(conn: &mut diesel::SqliteConnection) -> Vec<(i64, String, i64, String)> {
    use crate::db::schema::chunk;
    chunk::table
        .order(chunk::id)
        .select((chunk::id, chunk::source_id, chunk::ordinal, chunk::text))
        .load(conn)
        .expect("chunk query")
}

#[test]
fn parity_index_matches_python_schema_rows_and_five_searches() {
    let home = crate::paths::data_home().expect("definir AUDITEXT_HOME para probar la paridad con Python");
    let python = home.join(".venv/Scripts/python.exe");
    assert!(python.is_file(), "falta el Python de Auditext: {}", python.display());
    let work = scratch_dir("parity");
    let py_root = work.join("python");
    let rs_root = work.join("rust");
    let fixture_path = work.join("fixture.json");

    let (list, contents) = fixture_sources();
    let fixture_json = json!({
        "notebook_id": NB_ID,
        "title": "Inteligencia Artificial (Fixture)",
        "list": list,
        "contents": contents,
    });
    std::fs::write(&fixture_path, serde_json::to_string_pretty(&fixture_json).unwrap())
        .expect("write fixture");

    let queries = [
        "heurística admisible optimalidad",
        "aprendizaje supervisado y no supervisado",
        "F1-score precisión exhaustividad",
        "sobreajuste dropout regularización",
        "búsqueda no informada BFS DFS",
    ];
    let queries_json = serde_json::to_string(&queries).unwrap();

    // 1. Construir índice en Rust.
    let rs_db_path = index_path(DEFAULT_PROFILE, NB_ID, Some(&rs_root)).unwrap();
    std::fs::create_dir_all(rs_db_path.parent().unwrap()).unwrap();
    let mut rs_conn =
        diesel::SqliteConnection::establish(rs_db_path.to_string_lossy().as_ref()).unwrap();
    let cancel = AtomicBool::new(false);
    let rs_res = ingest_with_pause(
        &mut rs_conn,
        |action, id| match action {
            "list" => Ok(list.clone()),
            "content" => Ok(json!({"content": contents[id]})),
            _ => unreachable!(),
        },
        |_| {},
        NB_ID,
        false,
        false,
        &cancel,
        &mut |_| {},
    )
    .expect("rust ingest");
    register_local_subject(rs_db_path.parent().unwrap(), NB_ID, "Inteligencia Artificial (Fixture)")
        .expect("register rust subject");
    drop(rs_conn);

    // 2. Construir índice en Python y evaluar las 5 búsquedas sobre ambos índices con Python.
    let py_script = r"
import json, sqlite3, sys
from pathlib import Path
sys.path.insert(0, sys.argv[5])
from infrastructure.services.notebook_ingest import ingest
from infrastructure.services.notebook_lexical import retrieve_lexical
from infrastructure.services.notebooklm_service import NotebookRef
from infrastructure.services.resolver_material import index_path, register_local_subject

fixture = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
py_root = Path(sys.argv[2])
rs_db = Path(sys.argv[3])
queries = json.loads(sys.argv[4])

nb = fixture['notebook_id']
py_db = index_path('default', nb, root=py_root)
py_db.parent.mkdir(parents=True, exist_ok=True)

def fetch(action, ident):
    if action == 'list':
        return fixture['list']
    return {'content': fixture['contents'][ident]}

conn = sqlite3.connect(py_db)
res = ingest(conn, fetch, lambda _: None, notebook=nb, refresh=False, prune_missing=False)
conn.close()
register_local_subject(py_db.parent, NotebookRef(nb, fixture['title']))

def run_queries(db_path):
    c = sqlite3.connect(db_path)
    out = [retrieve_lexical(c, q, 900) for q in queries]
    c.close()
    return out

print(json.dumps({
    'ingest': res,
    'py_on_py': run_queries(py_db),
    'py_on_rs': run_queries(rs_db),
}, ensure_ascii=False))
";
    let output = Command::new(python)
        .args([
            "-B",
            "-c",
            py_script,
            fixture_path.to_str().unwrap(),
            py_root.to_str().unwrap(),
            rs_db_path.to_str().unwrap(),
            &queries_json,
        ])
        .arg(Path::new(env!("CARGO_MANIFEST_DIR")).join("../python"))
        .env("PYTHONUTF8", "1")
        .output()
        .expect("run python parity");
    assert!(
        output.status.success(),
        "python parity failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    let py_out: Value = serde_json::from_slice(&output.stdout).expect("parse python output");
    assert_eq!(py_out["py_on_py"], py_out["py_on_rs"], "Python lexical search diverged between Python and Rust DB");
    assert_eq!(py_out["ingest"]["chunks"].as_u64().unwrap() as usize, rs_res.chunks);

    // 3. Comparar esquema, filas y búsquedas desde Rust sobre ambas bases.
    let py_db_path = index_path(DEFAULT_PROFILE, NB_ID, Some(&py_root)).unwrap();
    let mut py_conn = open_index_readonly(&py_db_path).expect("open py db");
    let mut rs_conn = open_index_readonly(&rs_db_path).expect("open rs db");

    assert_eq!(dump_schema(&mut py_conn), dump_schema(&mut rs_conn), "SQLite schema mismatch");
    assert_eq!(dump_sources(&mut py_conn), dump_sources(&mut rs_conn), "source table rows mismatch");
    assert_eq!(dump_chunks(&mut py_conn), dump_chunks(&mut rs_conn), "chunk table rows mismatch");
    assert_eq!(
        local_subjects(DEFAULT_PROFILE, Some(&py_root)),
        local_subjects(DEFAULT_PROFILE, Some(&rs_root)),
        "catalog.sqlite3 mismatch"
    );

    for q in queries {
        let py_hits = retrieve_lexical(&mut py_conn, q, 900).expect("rs lexical on py db");
        let rs_hits = retrieve_lexical(&mut rs_conn, q, 900).expect("rs lexical on rs db");
        assert!(!rs_hits.is_empty(), "búsqueda sin resultados: {q}");
        assert_eq!(py_hits, rs_hits, "Rust lexical search diverged for: {q}");
    }
}
