"""Reproducción del audio de una transcripción guardada (separado de la vista)."""
from __future__ import annotations

import logging
import time

import tkinter as tk

import customtkinter as ctk

from infrastructure.audio.reproductor import reproductor

from design.tokens import FUENTES, OSCURO

P = OSCURO
logger = logging.getLogger(__name__)


class ReproductorHistorial:
    def _play_pause_history(self):
        if not self.selected_record:
            return
        
        file_path = self.selected_record["file_path"]
        
        if reproductor.ruta_solicitada != file_path:
            self._stop_history_playback()
            try:
                reproductor.iniciar(file_path)
            except Exception as e:
                show_error(self, "Error", f"No se pudo reproducir el audio: {e}")
                return
        else:
            if reproductor.reproduciendo:
                reproductor.pausar()
            else:
                reproductor.reanudar()
                
        self.update_history_player_ui()

    def _stop_history_playback(self):
        reproductor.detener()
        self.update_history_player_ui()

    def _seek_history(self, seconds):
        if not self.selected_record:
            return
        file_path = self.selected_record["file_path"]
        if reproductor.ruta_solicitada == file_path:
            if seconds > 0:
                reproductor.adelantar(seconds)
            else:
                reproductor.retroceder(abs(seconds))
            self.update_history_player_ui()

    def _on_slider_change(self, value):
        if self.selected_record and reproductor.ruta_solicitada == self.selected_record["file_path"]:
            curr = int(value)
            total = int(reproductor.duracion_total)
            def _fmt(s):
                h = s // 3600
                m = (s % 3600) // 60
                sec = s % 60
                if h > 0:
                    return f"{h}:{m:02d}:{sec:02d}"
                return f"{m:02d}:{sec:02d}"
            self.lbl_time_history.configure(
                text=f"{_fmt(curr)} / {_fmt(total)}"
            )

    def _on_slider_release(self, event):
        self._slider_dragging = False
        if self.selected_record and reproductor.ruta_solicitada == self.selected_record["file_path"]:
            new_pos = self.slider_history.get()
            reproductor.posicion_actual = new_pos
            import pygame
            if pygame.mixer.get_init():
                try:
                    if reproductor.reproduciendo:
                        pygame.mixer.music.play(start=new_pos)
                    else:
                        pygame.mixer.music.set_pos(new_pos)
                except pygame.error as exc:
                    logger.debug("No se pudo mover el audio: %s", exc)
            if reproductor.reproduciendo:
                reproductor.tiempo_inicio = time.time() - new_pos

    def update_history_player_ui(self):
        if not self.selected_record:
            return
            
        file_path = self.selected_record["file_path"]
        is_current = (reproductor.ruta_solicitada == file_path)
        
        if is_current:
            if reproductor.reproduciendo:
                self.btn_play_history.configure(text="")
            else:
                self.btn_play_history.configure(text="")
            
            curr = reproductor.obtener_tiempo_actual()
            self.lbl_time_history.configure(text=reproductor.obtener_tiempo_formateado())
            
            if not self._slider_dragging:
                self.slider_history.set(curr)
        else:
            self.btn_play_history.configure(text="")
            self.lbl_time_history.configure(text="00:00 / 00:00")
            self.slider_history.set(0)

    def _tick_history_player(self):
        if not self.winfo_exists():
            return
            
        if self.selected_record:
            file_path = self.selected_record["file_path"]
            if reproductor.ruta_solicitada == file_path:
                import pygame
                mixer_busy = False
                if pygame.mixer.get_init():
                    try:
                        mixer_busy = pygame.mixer.music.get_busy()
                    except pygame.error as exc:
                        logger.warning("No se pudo consultar el mixer: %s", exc)
                
                should_stop = False
                if pygame.mixer.get_init():
                    should_stop = not mixer_busy
                else:
                    should_stop = reproductor.obtener_tiempo_actual() >= reproductor.duracion_total

                if reproductor.reproduciendo and should_stop:
                    reproductor.detener()
                self.update_history_player_ui()
                
        self.after(100, self._tick_history_player)
