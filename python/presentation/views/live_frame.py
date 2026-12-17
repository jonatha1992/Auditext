"""Vista Transcripción en vivo (fachada)."""

from __future__ import annotations

from pathlib import Path
import queue
import subprocess
import tkinter as tk
from tkinter import filedialog
import customtkinter as ctk

from design.tokens import OSCURO
from infrastructure.services.live_transcriber import (
    DEFAULT_DIR,
    LANGUAGES,
    Transcriber,
)
from .live import actions, session, ui, waveform

P = OSCURO

__all__ = ["DEFAULT_DIR", "LiveFrame", "P"]


class LiveFrame(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(parent, fg_color="transparent")
        self.text_queue: queue.Queue[str] = queue.Queue()
        self.status_queue: queue.Queue[str] = queue.Queue()
        self.translate_var = tk.BooleanVar(value=False)
        self.record_var = tk.BooleanVar(value=True)
        self.worker = Transcriber(self.text_queue, self.status_queue)
        self.out_dir = DEFAULT_DIR
        self._controls_disabled = False

        ui.build_live_ui(self)
        self._refresh_sources()
        self.wave_canvas.bind("<Configure>", lambda event: self._init_wave_bars(event.width))
        self.after(150, self._drain_queues)

    def _init_wave_bars(self, canvas_width=None) -> None:
        waveform.init_wave_bars(self, canvas_width)

    def _draw_timeline(self, elapsed: float) -> None:
        waveform.draw_timeline(self, elapsed)

    def _animate_wave(self) -> None:
        waveform.animate_wave(self)

    def _toggle(self) -> None:
        if self.worker.is_running():
            self.worker.stop()
        else:
            source_info = self._source_map.get(self.source_var.get(), ("loopback", None))
            self.worker.start(
                language=LANGUAGES[self.lang_var.get()],
                out_dir=self.out_dir,
                source_type=source_info[0],
                source_val=source_info[1],
                translate=self.translate_var.get(),
                save_audio=self.record_var.get(),
            )
            self.toggle_btn.configure(text="Detener", fg_color=P.danger, hover_color=P.danger)

    def refresh_devices(self) -> None:
        self._refresh_sources()

    def _refresh_sources(self) -> None:
        session.refresh_sources(self)

    def _open_recordings_folder(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["explorer", str(self.out_dir)])

    def _choose_folder(self) -> None:
        initial = self.out_dir if self.out_dir.exists() else Path.home()
        chosen = filedialog.askdirectory(
            parent=self, initialdir=str(initial), title="Carpeta de grabaciones"
        )
        if chosen:
            self.out_dir = Path(chosen)
            self.path_label.configure(
                text=f"Pulsá Iniciar para comenzar\n{self.out_dir}",
                text_color=P.muted,
            )

    def _clear(self) -> None:
        self.output.delete("1.0", tk.END)

    def _summarize(self) -> None:
        actions.summarize_live(self)

    def _run_summary(self, text: str) -> None:
        actions.run_summary(self, text)

    def _summary_failed(self, msg: str) -> None:
        actions.summary_failed(self, msg)

    def _show_summary(self, summary: str) -> None:
        actions.show_summary(self, summary)

    def _save(self) -> None:
        actions.save_live_recording(self)

    def _append(self, text: str) -> None:
        at_bottom = self.output.yview()[1] >= 0.999
        val = self.output.get("1.0", "end-1c")
        if val and not val.endswith(("\n", " ", "	")):
            self.output.insert(tk.END, " " + text)
        else:
            self.output.insert(tk.END, text)
        if at_bottom:
            self.output.see(tk.END)

    def _set_status(self, text: str) -> None:
        low = text.lower()
        if "escuchando" in low:
            color = P.accent
        elif "error" in low:
            color = P.danger
        elif "cargando" in low:
            color = P.accent
        else:
            color = P.muted
        self.status_label.configure(text=f"●  {text}", text_color=color)

    def _drain_queues(self) -> None:
        session.drain_queues(self)

    def stop_worker(self) -> None:
        self.worker.stop()
