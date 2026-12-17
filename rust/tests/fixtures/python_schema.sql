-- Generado desde infrastructure/repositories/sqlite_repository.py (SQLiteTranscriptionRepository.init_db)

CREATE TABLE app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );

CREATE TABLE chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

CREATE TABLE transcripciones (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT UNIQUE,
                    file_name TEXT,
                    duration TEXT,
                    transcription TEXT,
                    summary TEXT,
                    language TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

CREATE INDEX idx_chat_messages_file
                ON chat_messages (file_path, id);
