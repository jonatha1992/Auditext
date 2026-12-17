diesel::table! {
    app_settings (key) {
        key -> Text,
        value -> Nullable<Text>,
    }
}

diesel::table! {
    chat_messages (id) {
        id -> BigInt,
        file_path -> Text,
        role -> Text,
        content -> Text,
        created_at -> Nullable<Timestamp>,
    }
}

diesel::table! {
    chunk (id) {
        id -> BigInt,
        source_id -> Text,
        ordinal -> BigInt,
        text -> Text,
    }
}

diesel::table! {
    embedding (chunk_id) {
        chunk_id -> BigInt,
        model -> Text,
        vector -> Binary,
    }
}

diesel::table! {
    notebook (id) {
        id -> Text,
        title -> Text,
    }
}

diesel::table! {
    source (id) {
        id -> Text,
        metadata -> Text,
        state -> Text,
        attempts -> BigInt,
        error -> Nullable<Text>,
        chars -> Nullable<BigInt>,
    }
}

diesel::table! {
    sqlite_sequence (name) {
        name -> Text,
        seq -> Nullable<BigInt>,
    }
}

diesel::table! {
    transcripciones (id) {
        id -> BigInt,
        file_path -> Nullable<Text>,
        file_name -> Nullable<Text>,
        duration -> Nullable<Text>,
        transcription -> Nullable<Text>,
        summary -> Nullable<Text>,
        language -> Nullable<Text>,
        created_at -> Nullable<Timestamp>,
    }
}

diesel::allow_tables_to_appear_in_same_query!(
    app_settings,
    chat_messages,
    chunk,
    embedding,
    notebook,
    source,
    sqlite_sequence,
    transcripciones,
);
