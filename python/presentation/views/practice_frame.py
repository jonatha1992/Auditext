"""Standalone AI-led oral practice view."""

from __future__ import annotations

from .interview_frame import InterviewFrame


class PracticeFrame(InterviewFrame):
    """Academic practice configured independently from question solving."""

    def __init__(self, parent):
        super().__init__(parent, fixed_mode="practica_oral")
        self._catalog_requested = False

    def open_catalog(self) -> None:
        if not self._catalog_requested:
            self._catalog_requested = True
            self._refresh_profiles()
