"""Bloqueo de la UI cuando el control remoto marca la licencia como suspendida."""

from __future__ import annotations

from tkinter import messagebox

from infrastructure.services.license_control import SUSPENDED_MESSAGE


def make_blocker(window, widgets: dict):
    """Devuelve el callback `set_blocked(bool)` que habilita/deshabilita la navegación y transcribir."""
    shown = {"dialog": False}

    def set_blocked(blocked: bool) -> None:
        state = "disabled" if blocked else "normal"
        for button in widgets.get("nav_buttons", []):
            button.configure(state=state)
        if widgets.get("boton_transcribir") is not None:
            widgets["boton_transcribir"].configure(state=state)
        if blocked and not shown["dialog"]:
            shown["dialog"] = True
            messagebox.showwarning("Licencia", SUSPENDED_MESSAGE, parent=window)
        elif not blocked:
            shown["dialog"] = False
            switch = widgets.get("switch_view")
            if switch is not None:
                switch("archivos")

    return set_blocked
