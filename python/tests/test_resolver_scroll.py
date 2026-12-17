import tkinter as tk
from unittest.mock import Mock

import customtkinter as ctk
import pytest

import config
from infrastructure.repositories.sqlite_repository import SQLiteTranscriptionRepository
from infrastructure.services.interview_live import InterviewAssist
from presentation.views.interview_frame import InterviewFrame


@pytest.mark.parametrize('width', [1366, 390])
def test_resolver_keeps_the_visible_line_through_streaming(width, monkeypatch, tmp_path):
    repository = SQLiteTranscriptionRepository(str(tmp_path / 'settings.sqlite3'))
    repository.init_db()
    monkeypatch.setattr(config, 'DB_PATH', repository.db_path)
    monkeypatch.setattr(config, 'repository', repository)
    monkeypatch.setenv('AUDITEXT_RESOLVER_INDEX_DIR', str(tmp_path / 'indexes'))
    try:
        root = ctk.CTk()
    except tk.TclError as exc:
        pytest.skip(f'Tk no disponible: {exc}')
    callback_error = Mock()
    root.report_callback_exception = callback_error
    try:
        root.geometry(f'{width}x768+-3000+0')
        frame = InterviewFrame(root, fixed_mode='resolver')
        frame.pack(fill='both', expand=True)
        frame.show_active()
        root.update()
        main, details = (box._textbox for box in frame.reply_boxes)
        transcript = frame.interviewer_box._textbox
        assert all(box.winfo_ismapped() for box in (main, details, transcript))

        def answer(length, *, partial, prefix='PRIMERA', rewritten=False):
            text = '\n'.join(f'{prefix} {i}: línea de prueba que puede ocupar varios renglones.'
                             for i in range(1, length + 1))
            if rewritten:
                text = text.replace(': línea', ': frase', 1)
            frame._apply_assist(InterviewAssist('Pregunta sintética', [text, text], partial=partial,
                                               marcadas=[text.replace(prefix, f'**{prefix}**'), text]))
            root.update()
            assert main.get('1.0', 'end-1c') == text
            assert main.tag_names('1.0') == ('clave',)

        def visible_line(box):
            top = box.index('@0,0')
            return top, box.dlineinfo(top)[1]

        frame._set_answer_loading(True)
        frame.interviewer_queue.put('Transcripción auxiliar\n' * 90)
        frame._append_batch(frame.interviewer_box, 'interviewer', frame.interviewer_queue)
        answer(40, partial=True)
        assert main.yview()[0] == 0
        assert transcript.yview()[1] == 1
        answer(55, partial=True)
        assert main.yview()[0] == 0

        main.yview('20.0')
        main.yview('scroll', 4, 'pixels')
        details.yview('20.0')
        root.update()
        anchor = visible_line(main)
        assert anchor[0] == '20.0' and main.yview()[0] > 0 and details.yview()[0] > 0
        answer(70, partial=True)
        assert visible_line(main) == anchor
        assert 0 < main.yview()[0] < main.yview()[1] < 1
        assert details.yview()[0] == 0

        main.yview('30.0')
        root.update()
        anchor = visible_line(main)
        answer(85, partial=False, rewritten=True)
        assert visible_line(main) == anchor
        assert 0 < main.yview()[0] < main.yview()[1] < 1
        assert transcript.yview()[1] == 1

        frame._set_answer_loading(True)
        answer(60, partial=False, prefix='SIGUIENTE')
        assert main.yview()[0] == 0
        assert main.index('@0,0') == '1.0'
        assert main.get('1.0', '1.end').startswith('SIGUIENTE 1:')
        callback_error.assert_not_called()
    finally:
        root.destroy()
