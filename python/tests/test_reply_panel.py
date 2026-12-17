import time
import tkinter as tk
from unittest.mock import Mock

import customtkinter as ctk
import pytest

import config
from infrastructure.repositories.sqlite_repository import SQLiteTranscriptionRepository
from presentation.views.interview_frame import InterviewFrame
from presentation.views.reply_panel import build_reply_panel


@pytest.fixture(scope='module')
def root():
    try:
        window = ctk.CTk()
    except tk.TclError as exc:
        pytest.skip(f'Tk no disponible: {exc}')
    window.geometry('1366x768+-3000+0')
    window.report_callback_exception = Mock()
    yield window
    window.destroy()


def _pump(window, seconds=1):
    started = time.monotonic()
    while time.monotonic() - started < seconds:
        window.update()


def test_reply_panel_sizes_boxes_and_collapses_empty_details(root):
    host = ctk.CTkFrame(root)
    host.pack(fill='both', expand=True)
    host.grid_columnconfigure(0, weight=1)
    host.grid_rowconfigure(0, weight=1)
    panel = build_reply_panel(host, practice=False, on_copy=Mock(), on_speak=Mock(), on_word_click=Mock())
    panel.frame.grid(row=0, column=0, sticky='nsew')
    _pump(root)
    assert panel.boxes[0].winfo_width() <= 900
    assert panel.titles[0].cget('text') == 'PARA DECIR'
    assert panel.titles[1].cget('text') == 'DETALLES Y EJEMPLOS'
    assert int(panel.main_card.grid_info()['column']) == 0
    assert int(panel.side_frame.grid_info()['column']) == 1
    assert panel.boxes[0].winfo_width() > panel.boxes[1].winfo_width()
    assert panel.support_frame.master is panel.side_frame
    empty_height = int(panel.boxes[1].cget('height'))
    panel.boxes[1]._reply_text = 'detalle'
    panel.sync_details()
    assert int(panel.boxes[1].cget('height')) > empty_height
    host.destroy()


def test_resolver_frame_panel_does_not_loop_on_configure(root, monkeypatch, tmp_path):
    repository = SQLiteTranscriptionRepository(str(tmp_path / 'settings.sqlite3'))
    repository.init_db()
    monkeypatch.setattr(config, 'DB_PATH', repository.db_path)
    monkeypatch.setattr(config, 'repository', repository)
    monkeypatch.setenv('AUDITEXT_RESOLVER_INDEX_DIR', str(tmp_path / 'indexes'))
    frame = InterviewFrame(root, fixed_mode='resolver')
    frame.pack(fill='both', expand=True)
    frame.show_active()
    events = []
    frame.reply_boxes[0].master.bind('<Configure>', lambda e: events.append(e.width), add='+')
    _pump(root)
    assert len(events) < 20
    root.report_callback_exception.assert_not_called()
    frame.destroy()
