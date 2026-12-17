use diesel::Queryable;
use diesel::Selectable;
use diesel::Insertable;

#[allow(dead_code)]
#[derive(Debug, Clone, Queryable, Selectable)]
#[diesel(table_name = crate::db::schema::transcripciones)]
pub struct Transcripcion {
    pub id: i64,
    pub file_path: Option<String>,
    pub file_name: Option<String>,
    pub duration: Option<String>,
    pub transcription: Option<String>,
    pub summary: Option<String>,
    pub language: Option<String>,
    pub created_at: Option<String>,
}

#[derive(Debug, Clone, Insertable)]
#[diesel(table_name = crate::db::schema::transcripciones)]
pub struct NuevaTranscripcion<'a> {
    pub file_path: &'a str,
    pub file_name: &'a str,
    pub duration: &'a str,
    pub transcription: &'a str,
    pub summary: &'a str,
    pub language: &'a str,
}
