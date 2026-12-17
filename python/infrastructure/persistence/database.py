"""SQLite engine and transactional sessions."""
import os
os.environ.setdefault("DISABLE_SQLALCHEMY_CEXT_RUNTIME", "1")
from contextlib import contextmanager
from functools import lru_cache
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool


@lru_cache(maxsize=None)
def session_factory(db_path):
    engine = create_engine(URL.create("sqlite", database=os.path.abspath(db_path)), poolclass=NullPool)
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope(db_path):
    session = session_factory(os.path.abspath(db_path))()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
