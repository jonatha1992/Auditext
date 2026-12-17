"""ORM mapping of the original SQLite schema."""
import os
os.environ.setdefault("DISABLE_SQLALCHEMY_CEXT_RUNTIME", "1")

from sqlalchemy import Column, Integer, Text, TIMESTAMP, Index, func
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class Transcription(Base):
    __tablename__ = "transcripciones"
    __table_args__ = {"sqlite_autoincrement": True}
    id = Column(Integer, primary_key=True)
    file_path = Column(Text, unique=True)
    file_name = Column(Text)
    duration = Column(Text)
    transcription = Column(Text)
    summary = Column(Text)
    language = Column(Text)
    created_at = Column(TIMESTAMP, server_default=func.current_timestamp())


class Setting(Base):
    __tablename__ = "app_settings"
    key = Column(Text, primary_key=True, nullable=True)
    value = Column(Text)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("idx_chat_messages_file", "file_path", "id"), {"sqlite_autoincrement": True})
    id = Column(Integer, primary_key=True)
    file_path = Column(Text, nullable=False)
    role = Column(Text, nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(TIMESTAMP, server_default=func.current_timestamp())
