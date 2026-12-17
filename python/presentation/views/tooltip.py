"""Lightweight tooltip for CustomTkinter widgets.

Usage:
    from tooltip import Tooltip
    Tooltip(widget, "Explanation text")
"""
import tkinter as tk
import customtkinter as ctk

from design.tokens import OSCURO, FUENTES

P = OSCURO  # la app corre en modo oscuro (main.py: set_appearance_mode('dark'))


class Tooltip:
    """Shows a dark themed tooltip on hover after a short delay."""

    _BG = P.surface
    _FG = P.text
    _BORDER = P.line
    _DELAY_MS = 600
    _WRAP = 260

    def __init__(self, widget: tk.Widget, text: str):
        self._widget = widget
        self._text = text
        self._tip_win: tk.Toplevel | None = None
        self._after_id: str | None = None

        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._cancel, add="+")
        widget.bind("<ButtonPress>", self._cancel, add="+")
        widget.bind("<Destroy>", self._cancel, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        self._after_id = self._widget.after(self._DELAY_MS, self._show)

    def _cancel(self, _event=None):
        if self._after_id:
            try:
                self._widget.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        self._hide()

    def _show(self):
        if self._tip_win:
            return
        # Si el <Leave> se pierde (cambio de vista, otra ventana al frente) el
        # globo quedaba fijo tapando el contenido; se va solo a los 4 s.
        self._after_id = self._widget.after(4000, self._hide)
        try:
            # Resolve root coordinates
            toplevel = self._widget.winfo_toplevel()
            parent_x = toplevel.winfo_x()
            
            widget_x = self._widget.winfo_rootx()
            widget_y = self._widget.winfo_rooty()
            widget_w = self._widget.winfo_width()
            widget_h = self._widget.winfo_height()
            
            # Left rail (~historial list): tip to the right so it never clips
            # above the card. Wider threshold covers 260px left column.
            relative_x = widget_x - parent_x
            if relative_x < 320:
                x = widget_x + widget_w + 12
                y = widget_y + (widget_h - 32) // 2
            else:
                # Content buttons: Position above the button, centered
                x = widget_x + (widget_w - 220) // 2
                if x < widget_x - 20:
                    x = widget_x - 20
                y = widget_y - 42
                # If above would clip the window top, flip below
                if y < toplevel.winfo_rooty() + 8:
                    y = widget_y + widget_h + 8
        except Exception:
            return

        self._tip_win = tw = tk.Toplevel(self._widget.winfo_toplevel())
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        tw.attributes("-topmost", True)
        tw.lift()

        outer = tk.Frame(tw, bg=self._BORDER, bd=1)
        outer.pack()

        inner = tk.Frame(outer, bg=self._BG, padx=10, pady=6)
        inner.pack(fill=tk.BOTH)

        tk.Label(
            inner,
            text=self._text,
            bg=self._BG,
            fg=self._FG,
            font=(FUENTES[0], 10),
            wraplength=self._WRAP,
            justify=tk.LEFT,
        ).pack()

    def _hide(self):
        if self._tip_win:
            try:
                self._tip_win.destroy()
            except tk.TclError:
                pass
            self._tip_win = None
