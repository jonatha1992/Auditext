import json
import sqlite3
import sys
from contextlib import closing
from functools import partial
from types import SimpleNamespace

import pytest

from infrastructure.services import notebooklm_sources, resolver_material
from infrastructure.services.notebooklm_service import NotebookRef
from infrastructure.services.resolver_import import import_notebook

PROFILE = 'Estudio'
NOTEBOOK = NotebookRef('10000000-0000-0000-0000-000000000001', 'Materia de prueba')
A = '20000000-0000-0000-0000-000000000001'
B = '20000000-0000-0000-0000-000000000002'
C = '20000000-0000-0000-0000-000000000003'


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv('AUDITEXT_RESOLVER_INDEX_DIR', str(tmp_path / 'indexes'))
    exe = tmp_path / 'nlm.exe'
    monkeypatch.setattr(notebooklm_sources, '_nlm_executable', lambda: str(exe))
    client = SimpleNamespace(rows=[{'id': A}, {'id': B}], calls=[], content={
        A: {'content': 'Bisección por cambio de signo'}, B: {'content': 'Interpolación por polinomios'},
    })

    def run(command, **options):
        executable, family, action, identifier, mode, flag, profile = command
        assert (executable, family, mode, flag) == (str(exe), 'source', '--json', '--profile')
        assert profile == options['env']['NLM_PROFILE']
        client.calls.append((action, identifier, profile))
        if action == 'list':
            assert identifier == NOTEBOOK.id
            payload = client.rows
        else:
            assert action == 'content'
            payload = client.content[identifier]
        if isinstance(payload, int):
            return SimpleNamespace(returncode=1, stdout='', stderr=f'HTTP {payload} contenido privado')
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr='')

    monkeypatch.setattr(notebooklm_sources.subprocess, 'run', run)
    return client


def test_tk_import_updates_local_catalog_without_overwriting_selection(client, monkeypatch, tmp_path):
    import socket
    import tkinter as tk
    from threading import Event, get_ident
    from time import monotonic
    from unittest.mock import Mock

    import customtkinter as ctk

    import config
    from infrastructure.repositories.sqlite_repository import SQLiteTranscriptionRepository
    from infrastructure.services import notebooklm_service as nlm
    from presentation.views.interview_frame import InterviewFrame
    from presentation.views.interview_material_ui import NOTEBOOK_PLACEHOLDER

    try:
        root = ctk.CTk()
    except tk.TclError as exc:
        pytest.skip(f'Tk no disponible: {exc}')

    def wait_for(predicate):
        deadline = monotonic() + 5
        while not predicate() and monotonic() < deadline:
            root.update()
            root.tk.call('after', 10)
        assert predicate()

    def select(combo, label):
        combo.set('')
        combo._arrow.invoke()
        root.update()
        choices = combo._listbox
        index = choices.get(0, tk.END).index(label)
        x, y, width, height = choices.bbox(index)
        choices.event_generate('<ButtonPress-1>', x=x + width // 2, y=y + height // 2)
        choices.event_generate('<ButtonRelease-1>', x=x + width // 2, y=y + height // 2)
        assert combo.get() == label

    callbacks = Mock()
    root.report_callback_exception = callbacks
    repo = SQLiteTranscriptionRepository(str(tmp_path / 'settings.sqlite3'))
    repo.init_db()
    monkeypatch.setattr(config, 'repository', repo)
    profiles = Mock(return_value=[nlm.ProfileRef(PROFILE), nlm.ProfileRef('Otra')])
    notebooks = Mock(return_value=[NOTEBOOK])
    monkeypatch.setattr(nlm, 'list_profiles', profiles)
    monkeypatch.setattr(nlm, 'list_notebooks', notebooks)
    connect = Mock(side_effect=AssertionError('Conexión externa durante la prueba'))
    monkeypatch.setattr(socket.socket, 'connect', connect)
    run = notebooklm_sources.subprocess.run
    entered, release = Event(), Event()
    tk_thread = get_ident()

    def delayed_run(command, **options):
        assert get_ident() != tk_thread
        if command[2] == 'list' and command[-1] == 'Otra':
            entered.set()
            assert release.wait(5)
        return run(command, **options)

    monkeypatch.setattr(notebooklm_sources.subprocess, 'run', delayed_run)
    try:
        frame = InterviewFrame(root, fixed_mode='resolver')
        frame.pack(fill='both', expand=True)
        root.update()
        profiles.assert_not_called()
        notebooks.assert_not_called()
        assert not client.calls
        local_combo = getattr(frame, 'notebook_combo')
        assert local_combo.cget('state') == 'disabled'

        getattr(frame, 'import_subject_button').invoke()
        dialog = getattr(frame, '_resolver_import_dialog')
        headings = [widget.cget('text') for widget in dialog.winfo_children() if isinstance(widget, ctk.CTkLabel)]
        assert headings == ['Importar desde NotebookLM']
        wait_for(lambda: dialog.profile_combo.cget('state') == 'readonly')
        profiles.assert_called_once_with()
        notebooks.assert_not_called()
        assert dialog.import_button.cget('state') == 'disabled'
        select(dialog.profile_combo, PROFILE)
        wait_for(lambda: dialog.notebook_combo.cget('state') == 'readonly')
        notebooks.assert_called_once_with(profile=PROFILE)
        select(dialog.notebook_combo, NOTEBOOK.label)
        dialog.import_button.invoke()
        wait_for(lambda: 'Descargadas: 2' in dialog.status.cget('text'))
        assert 'Pasajes: 2' in dialog.status.cget('text')
        assert client.calls == [('list', NOTEBOOK.id, PROFILE), ('content', A, PROFILE), ('content', B, PROFILE)]
        label = f'{NOTEBOOK.label} ({PROFILE})'
        assert local_combo.cget('values') == [label]
        assert local_combo.get() == NOTEBOOK_PLACEHOLDER
        select(local_combo, label)
        setting = getattr(frame, '_local_subject_setting')
        saved = f'{PROFILE}/{NOTEBOOK.id}'
        assert repo.get_setting(setting) == saved

        path = resolver_material.index_path(PROFILE, NOTEBOOK.id)
        assert path is not None
        with closing(sqlite3.connect(path)) as db:
            passages = db.execute('SELECT id, text FROM chunk ORDER BY id').fetchall()
            assert len(passages) == 2
            client.calls.clear()
            dialog.import_button.invoke()
            wait_for(lambda: 'Reutilizadas: 2' in dialog.status.cget('text'))
            assert client.calls == [('list', NOTEBOOK.id, PROFILE)]

            original_rows = client.rows
            client.rows = 403
            dialog.import_button.invoke()
            wait_for(lambda: 'No se pudo importar' in dialog.status.cget('text'))
            assert 'contenido privado' not in dialog.status.cget('text')
            assert dialog.import_button.cget('state') == 'normal'
            assert db.execute('SELECT id, text FROM chunk ORDER BY id').fetchall() == passages
            assert local_combo.get() == label

        client.rows = original_rows
        select(dialog.profile_combo, 'Otra')
        wait_for(lambda: dialog.notebook_combo.cget('state') == 'readonly')
        select(dialog.notebook_combo, NOTEBOOK.label)
        dialog.import_button.invoke()
        wait_for(entered.is_set)
        assert dialog.import_button.cget('state') == 'disabled'
        getattr(frame, 'clear_subject_button').invoke()
        assert repo.get_setting(setting) == '-'
        release.set()
        wait_for(lambda: 'Descargadas: 2' in dialog.status.cget('text'))
        assert local_combo.cget('values') == [label, f'{NOTEBOOK.label} (Otra)']
        assert local_combo.get() == NOTEBOOK_PLACEHOLDER
        assert frame._active_notebook_id is None
        assert repo.get_setting(setting) == '-'
        assert resolver_material.local_subjects('Otra') == [NOTEBOOK]
        dialog.close_button.invoke()
        assert not dialog.winfo_exists()
        connect.assert_not_called()
        callbacks.assert_not_called()
    finally:
        release.set()
        root.destroy()


def test_incremental_import_preserves_passages_and_reads_offline(client):
    sync = partial(import_notebook, PROFILE, NOTEBOOK.id, NOTEBOOK.title,
                   catalog_profile=PROFILE, catalog=[NOTEBOOK])
    path = resolver_material.index_path(PROFILE, NOTEBOOK.id)
    assert path is not None
    material = resolver_material.ResolverMaterial(path, '')
    first = sync()
    assert (first['fetched'], first['chunks'], first['failed']) == (2, 2, 0)
    assert client.calls == [('list', NOTEBOOK.id, PROFILE), ('content', A, PROFILE), ('content', B, PROFILE)]

    with closing(sqlite3.connect(path)) as conn:
        original_ids = conn.execute('SELECT id FROM chunk ORDER BY id').fetchall()
        client.calls.clear()
        repeat = sync()
        assert (repeat['reused'], repeat['fetched'], repeat['chunks']) == (2, 0, 2)
        assert client.calls == [('list', NOTEBOOK.id, PROFILE)]
        assert conn.execute('SELECT id FROM chunk ORDER BY id').fetchall() == original_ids

    client.rows = [{'id': A, 'modified': 1}, {'id': C}]
    client.content.update({A: 403, C: {'content': 'Geometría de triángulos'}})
    mixed = sync()
    assert (mixed['failed'], mixed['retained'], mixed['fetched'], mixed['chunks']) == (1, 1, 1, 3)
    assert mixed['errors'] == {'exit 1: 403': 1}
    assert material.retrieve('bisección', 1800) == 'Bisección por cambio de signo'
    assert material.retrieve('interpolación', 1800) == 'Interpolación por polinomios'

    client.content[A] = {'content': 'Bisección por intervalo acotado'}
    updated = sync()
    assert (updated['fetched'], updated['reused'], updated['failed'], updated['chunks']) == (1, 1, 0, 3)
    assert material.retrieve('signo', 1800) == ''

    for invalid_list in (503, [], [{'id': A}, {'id': A}]):
        client.rows = invalid_list
        with pytest.raises(notebooklm_sources.SourceError):
            sync()

    attempts = []
    guarded = True

    def audit(event, args):
        if guarded and (event.startswith('socket.') or event in {'subprocess.Popen', 'os.system'}):
            attempts.append(event)
            raise AssertionError(f'Operación externa durante consulta local: {event}')

    sys.addaudithook(audit)
    client.calls.clear()
    try:
        assert resolver_material.local_subjects(PROFILE) == [NOTEBOOK]
        assert resolver_material.local_subjects(PROFILE.lower()) == []
        assert material.retrieve('bisección', 1800) == 'Bisección por intervalo acotado'
        assert material.retrieve('geometría', 1800) == 'Geometría de triángulos'
    finally:
        guarded = False
    assert attempts == client.calls == []


@pytest.mark.parametrize(('profile', 'identifier', 'title', 'catalog_profile'), [
    ('', NOTEBOOK.id, NOTEBOOK.title, ''), (PROFILE, 'malformado', NOTEBOOK.title, PROFILE),
    (PROFILE, A, NOTEBOOK.title, PROFILE), (PROFILE, NOTEBOOK.id, '', PROFILE),
    (PROFILE, NOTEBOOK.id, 'Otro título', PROFILE), (PROFILE, NOTEBOOK.id, NOTEBOOK.title, 'default'),
])
def test_selection_must_match_catalog_before_io(client, tmp_path, profile, identifier, title, catalog_profile):
    with pytest.raises(ValueError, match='catálogo'):
        import_notebook(profile, identifier, title, catalog_profile=catalog_profile, catalog=[NOTEBOOK])
    assert client.calls == []
    assert not (tmp_path / 'indexes').exists()


def test_catalog_preserves_legacy_and_only_registers_usable_notebooks(client):
    legacy = (resolver_material.IA_ID, resolver_material.NUMERICAL_ID, resolver_material.PROJECTS_ID)
    for identifier in legacy:
        path = resolver_material.index_path('default', identifier)
        assert path is not None
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript('CREATE TABLE legacy (id INTEGER PRIMARY KEY)')
    client.rows = [{'id': A}]
    client.content[A] = {'content': '  '}
    unavailable = import_notebook('default', NOTEBOOK.id, NOTEBOOK.title, catalog_profile='default', catalog=[NOTEBOOK])
    assert (unavailable['available'], unavailable['failed']) == (0, 1)
    assert tuple(ref.id for ref in resolver_material.local_subjects('default')) == legacy

    client.content[A] = {'content': 'Pasaje válido'}
    import_notebook('default', NOTEBOOK.id, NOTEBOOK.title, catalog_profile='default', catalog=[NOTEBOOK])
    renamed = NotebookRef(NOTEBOOK.id, 'Título actualizado')
    result = import_notebook('default', renamed.id, renamed.title, catalog_profile='default', catalog=[renamed])
    assert result['reused'] == 1
    subjects = resolver_material.local_subjects('default')
    assert tuple(ref.id for ref in subjects) == (*legacy, NOTEBOOK.id)
    assert subjects[-1] == renamed
