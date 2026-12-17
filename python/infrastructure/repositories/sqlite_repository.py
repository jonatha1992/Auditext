import os
import re
import shutil
import time
from typing import Any

from infrastructure.persistence.database import session_factory, session_scope
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import SQLAlchemyError
from infrastructure.persistence.models import Base, ChatMessage, Setting, Transcription
from core.interfaces.interfaces import TranscriptionRepository
from core.domain.entities import TranscriptionRecord
from config import logger


class SQLiteTranscriptionRepository(TranscriptionRepository):
    def __init__(self, db_path: str, logger_instance=logger):
        self.db_path = db_path
        self.logger = logger_instance

    def init_db(self) -> None:
        try:
            engine = session_factory(os.path.abspath(self.db_path)).kw["bind"]
            Base.metadata.create_all(engine)
            for index in ChatMessage.__table__.indexes:
                index.create(engine, checkfirst=True)
            self.logger.info("Base de datos SQLite inicializada exitosamente.")
        except SQLAlchemyError as exc:
            self.logger.error("Error al inicializar la base de datos: %s", exc)

    def get_managed_audio_dir(self) -> str:
        base_dir = os.path.dirname(self.db_path)
        path = os.path.join(base_dir, "data", "audios")
        os.makedirs(path, exist_ok=True)
        return path

    def import_audio_to_system(self, src_path: str) -> str:
        if not src_path or not os.path.exists(src_path):
            return src_path
        
        managed_dir = self.get_managed_audio_dir()
        try:
            if os.path.dirname(os.path.abspath(src_path)) == os.path.abspath(managed_dir):
                return src_path
                
            base_name = os.path.basename(src_path)
            timestamp = int(time.time())
            unique_name = f"{timestamp}_{base_name}"
            dest_path = os.path.join(managed_dir, unique_name)
            
            shutil.copy2(src_path, dest_path)
            self.logger.info(f"Archivo de audio copiado al sistema: {dest_path}")
            return dest_path
        except Exception as e:
            self.logger.error(f"Error al copiar archivo de audio al sistema: {e}")
            return src_path

    @staticmethod
    def _record(row):
        return TranscriptionRecord(file_path=row.file_path, file_name=row.file_name,
            duration=row.duration, transcription=row.transcription, summary=row.summary,
            language=row.language, created_at=str(row.created_at) if row.created_at else None,
            record_id=row.id)

    def save(self, record: TranscriptionRecord) -> str:
        saved_path = record.file_path
        try:
            if record.file_path and os.path.exists(record.file_path):
                _, ext = os.path.splitext(record.file_path.lower())
                if ext in {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".mp4", ".aac", ".opus"}:
                    saved_path = self.import_audio_to_system(record.file_path)
            values = dict(file_path=saved_path, file_name=record.file_name,
                duration=record.duration, transcription=record.transcription,
                summary=record.summary, language=record.language)
            with session_scope(self.db_path) as session:
                stmt = insert(Transcription).values(**values)
                changes = {key: getattr(stmt.excluded, key) for key in values if key != "file_path"}
                changes["created_at"] = func.current_timestamp()
                session.execute(stmt.on_conflict_do_update(index_elements=[Transcription.file_path], set_=changes))
            return saved_path
        except Exception as exc:
            self.logger.error("Error al guardar transcripci?n: %s", exc)
            raise

    def get(self, file_path: str) -> TranscriptionRecord | None:
        try:
            with session_scope(self.db_path) as session:
                row = session.scalar(select(Transcription).where(Transcription.file_path == file_path))
                if row is None and file_path:
                    base = os.path.basename(file_path)
                    pattern = re.compile(rf"^\d+_{re.escape(base)}$")
                    candidates = session.scalars(select(Transcription).where(
                        Transcription.file_path.endswith("_" + base, autoescape=True))).yield_per(100)
                    row = next((item for item in candidates if item.file_path and
                        pattern.match(os.path.basename(item.file_path))), None)
                return self._record(row) if row else None
        except SQLAlchemyError as exc:
            self.logger.error("Error al obtener transcripci?n para %s: %s", file_path, exc)
            return None

    def get_all(self) -> list[TranscriptionRecord]:
        try:
            with session_scope(self.db_path) as session:
                rows = session.scalars(select(Transcription).order_by(Transcription.created_at.desc()))
                return [self._record(row) for row in rows]
        except SQLAlchemyError as exc:
            self.logger.error("Error al obtener transcripciones: %s", exc)
            return []

    def delete(self, file_path: str) -> None:
        try:
            if file_path:
                managed_dir = self.get_managed_audio_dir()
                if os.path.dirname(os.path.abspath(file_path)) == os.path.abspath(managed_dir):
                    try:
                        if os.path.exists(file_path):
                            os.remove(file_path)
                    except OSError as exc:
                        self.logger.error("Error al borrar audio %s: %s", file_path, exc)
            with session_scope(self.db_path) as session:
                session.execute(delete(Transcription).where(Transcription.file_path == file_path))
                session.execute(delete(ChatMessage).where(ChatMessage.file_path == file_path))
        except (SQLAlchemyError, OSError) as exc:
            self.logger.error("Error al eliminar transcripci?n: %s", exc)

    def rename(self, file_path: str, new_name: str) -> bool:
        try:
            with session_scope(self.db_path) as session:
                session.execute(update(Transcription).where(Transcription.file_path == file_path).values(file_name=new_name))
            return True
        except SQLAlchemyError as exc:
            self.logger.error("Error al renombrar transcripci?n: %s", exc)
            return False

    def get_stats(self) -> dict[str, Any]:
        count = 0
        try:
            with session_scope(self.db_path) as session:
                count = session.scalar(select(func.count()).select_from(Transcription))
        except SQLAlchemyError as exc:
            self.logger.error("Error al obtener estad?sticas: %s", exc)
        try:
            size_kb = os.path.getsize(self.db_path) / 1024.0 if os.path.exists(self.db_path) else 0.0
        except OSError as exc:
            self.logger.error("Error al obtener tama?o de BD: %s", exc)
            size_kb = 0.0
        return {"total_records": count, "size_kb": size_kb}

    def clear(self) -> None:
        try:
            with session_scope(self.db_path) as session:
                session.execute(delete(Transcription))
                session.execute(delete(ChatMessage))
        except SQLAlchemyError as exc:
            self.logger.error("Error al vaciar la base de datos: %s", exc)

    def update_summary(self, file_path: str, summary: str) -> None:
        try:
            with session_scope(self.db_path) as session:
                session.execute(update(Transcription).where(Transcription.file_path == file_path).values(summary=summary))
        except SQLAlchemyError as exc:
            self.logger.error("Error al actualizar resumen: %s", exc)

    def add_chat_message(self, file_path: str, role: str, content: str) -> None:
        try:
            with session_scope(self.db_path) as session:
                session.add(ChatMessage(file_path=file_path, role=role, content=content))
        except SQLAlchemyError as exc:
            self.logger.error("Error al guardar mensaje de chat: %s", exc)

    def get_chat_messages(self, file_path: str) -> list[dict]:
        try:
            with session_scope(self.db_path) as session:
                rows = session.execute(select(ChatMessage.role, ChatMessage.content, ChatMessage.created_at)
                    .where(ChatMessage.file_path == file_path).order_by(ChatMessage.id))
                return [{"role": role, "content": content, "created_at": str(created) if created else None}
                    for role, content, created in rows]
        except SQLAlchemyError as exc:
            self.logger.error("Error al leer el chat: %s", exc)
            return []

    def clear_chat(self, file_path: str) -> None:
        try:
            with session_scope(self.db_path) as session:
                session.execute(delete(ChatMessage).where(ChatMessage.file_path == file_path))
        except SQLAlchemyError as exc:
            self.logger.error("Error al borrar el chat: %s", exc)

    def get_setting(self, key: str) -> str | None:
        try:
            with session_scope(self.db_path) as session:
                return session.scalar(select(Setting.value).where(Setting.key == key))
        except SQLAlchemyError as exc:
            self.logger.error("Error al leer setting %s: %s", key, exc)
            return None

    def set_setting(self, key: str, value: str) -> None:
        try:
            with session_scope(self.db_path) as session:
                stmt = insert(Setting).values(key=key, value=value)
                session.execute(stmt.on_conflict_do_update(index_elements=[Setting.key], set_={"value": stmt.excluded.value}))
        except SQLAlchemyError as exc:
            self.logger.error("Error al guardar setting %s: %s", key, exc)
