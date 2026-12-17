import sqlite3
import sys
from contextlib import closing
from inspect import unwrap
from unittest.mock import Mock

import pytest

from infrastructure.services import interview_live, notebooklm_service, resolver_material
from tools.ia_pilot_ingest import SCHEMA


def test_resolver_reads_only_selected_profile_and_uuid(tmp_path, monkeypatch):
    monkeypatch.setenv('AUDITEXT_RESOLVER_INDEX_DIR', str(tmp_path))
    profile = resolver_material.DEFAULT_PROFILE
    notebook = resolver_material.IA_ID
    scopes = {
        (profile, notebook): 'bisección: marcador alfa',
        (profile.upper(), notebook): 'bisección: marcador beta',
        (profile, resolver_material.NUMERICAL_ID): 'bisección: marcador gamma',
    }
    for (account, uuid), text in scopes.items():
        path = resolver_material.index_path(account, uuid)
        assert path is not None
        path.parent.mkdir(exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO source VALUES (?, '{}', 'ok', 1, NULL, ?)", (uuid, len(text)))
            db.execute('INSERT INTO chunk VALUES (?, ?, ?, ?)', (1, uuid, 1, text))

    for (account, uuid), text in scopes.items():
        path = resolver_material.index_path(account, uuid)
        assert path is not None
        assert resolver_material.ResolverMaterial(path, '').retrieve('bisección', 1800) == text
    assert {ref.id for ref in resolver_material.local_subjects(profile)} == {notebook, resolver_material.NUMERICAL_ID}
    assert resolver_material.local_subjects(profile.upper()) == []
    assert resolver_material.index_path(profile, notebook.upper()) is None


@pytest.mark.parametrize('cached', ['Guía: bisección.', ' ', '[NotebookLM · Materia]\n  '])
def test_resolver_prefers_nonempty_guide_to_fts(tmp_path, monkeypatch, cached):
    path = tmp_path / 'resolver.sqlite3'
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO source VALUES ('demo', '{}', 'ok', 1, NULL, 19)")
        db.execute("INSERT INTO chunk VALUES (1, 'demo', 1, 'Bisección indexada.')")
    index = Mock(wraps=resolver_material.open_index)
    monkeypatch.setattr(resolver_material, 'open_index', index)
    written = 'Apunte escrito adicional.'
    key = notebooklm_service.study_context_key
    settings = {
        key('default', resolver_material.IA_ID): cached,
        key('DEFAULT', resolver_material.IA_ID): 'Guía de otra cuenta',
        key('default', resolver_material.NUMERICAL_ID): 'Guía de otra materia',
        f'notebooklm_context_{resolver_material.IA_ID}': 'Guía sin procedencia',
    }
    guide = notebooklm_service.cached_study_context(settings.get, 'default', resolver_material.IA_ID)
    material = resolver_material.ResolverMaterial(path, written, written, guide=guide)
    result = material.retrieve('¿Cómo funciona la bisección?', 1800)
    if cached.startswith('Guía'):
        assert result == f'{cached}\n\n{written}'
        index.assert_not_called()
    else:
        assert result == f'Bisección indexada.\n\n{written}'
        index.assert_called_once_with(path)


@pytest.mark.parametrize('index_state', ['missing', 'corrupt', 'no_match'])
@pytest.mark.parametrize('fallback', ['La bisección reduce un intervalo a la mitad.', ''])
def test_resolver_uses_only_available_fallback(tmp_path, monkeypatch, index_state, fallback):
    path = tmp_path / 'resolver.sqlite3'
    if index_state == 'corrupt':
        path.write_bytes(b'not SQLite')
    elif index_state == 'no_match':
        with closing(sqlite3.connect(path)) as db:
            db.executescript(SCHEMA)

    material = resolver_material.ResolverMaterial(path, fallback)
    provider_answer = interview_live.InterviewAssist(pregunta_es='Bisección', respuestas=['Reduce el intervalo.'])
    provider = Mock(return_value=provider_answer)
    monkeypatch.setattr(interview_live, 'COACH_MODELS', [])
    monkeypatch.setattr(interview_live, 'has_fallback_provider', lambda: True)
    monkeypatch.setattr(interview_live, '_fallback_assist', provider)

    result = unwrap(interview_live.coach_assist)(material, '¿Cómo funciona la bisección?', mode='resolver')

    if fallback:
        provider.assert_called_once()
        assert fallback in provider.call_args.args[0]
        assert result is provider_answer
    else:
        provider.assert_not_called()
        assert result is not None and result.provider == 'Validación local'
    assert path.exists() == (index_state != 'missing')


def test_index_path_uses_executable_dir_when_frozen_and_respects_env_override(tmp_path, monkeypatch):
    monkeypatch.delenv('AUDITEXT_RESOLVER_INDEX_DIR', raising=False)
    monkeypatch.delenv('AUDITEXT_HOME', raising=False)
    fake_exe = tmp_path / 'dist' / 'AudioText' / 'AudioText.exe'
    fake_exe.parent.mkdir(parents=True)
    fake_exe.write_bytes(b'')
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'executable', str(fake_exe))
    monkeypatch.setattr(sys, '_MEIPASS', str(fake_exe.parent / '_internal'), raising=False)

    resolved = resolver_material.index_path('default', resolver_material.IA_ID)
    expected = fake_exe.parent.resolve() / '.cache' / 'resolver-fts' / 'default' / f'{resolver_material.IA_ID}.sqlite3'
    assert resolved == expected
    assert '_internal' not in resolved.parts

    custom_root = tmp_path / 'override'
    monkeypatch.setenv('AUDITEXT_RESOLVER_INDEX_DIR', str(custom_root))
    assert resolver_material.index_path('default', resolver_material.IA_ID) == (
        custom_root / 'default' / f'{resolver_material.IA_ID}.sqlite3'
    )
