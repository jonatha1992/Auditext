"""Combo con búsqueda por teclado y lista desplazable.

``CTkComboBox`` no deja escribir y su desplegable no scrollea: con 59 materias
o muchas cuentas, la lista se sale de la pantalla y no hay forma de llegar al
final. Este widget mantiene el mismo aspecto, pero el campo es editable (lo
que se escribe filtra), la lista se puede recorrer con la rueda, las flechas,
PageUp/PageDown o la barra lateral, y Enter confirma la primera coincidencia.
"""

from __future__ import annotations

import tkinter as tk
import unicodedata
from typing import Callable, Iterable

import customtkinter as ctk


def _fold(text: str) -> str:
    """Minúsculas sin acentos: «inteligencia» encuentra «INTELIGENCIA».

    Se usa también contra el placeholder, para que «seleccioná» no invente
    coincidencias cuando el campo todavía muestra la ayuda.
    """
    normalized = unicodedata.normalize('NFD', (text or '').lower())
    return ''.join(c for c in normalized if unicodedata.category(c) != 'Mn')


class SearchableCombo(ctk.CTkFrame):
    """Select de una sola línea con búsqueda incremental."""

    def __init__(
        self,
        master,
        *,
        variable: tk.StringVar,
        values: Iterable[str],
        command: Callable[[str], None] | None = None,
        placeholder: str = '',
        height: int = 30,
        rows: int = 9,
        surface: str = '#1b1b1f',
        border: str = '#3a3a42',
        text_color: str = '#f2f2f5',
        muted: str = '#9a9aa5',
        accent: str = '#4f7cff',
        font=('Segoe UI', 11),
    ) -> None:
        super().__init__(master, fg_color='transparent', height=height)
        self._variable = variable
        self._command = command
        self._values: list[str] = list(values)
        self._placeholder = placeholder
        self._rows = rows
        self._height = height
        self._font = font
        self._surface = surface
        self._border = border
        self._text = text_color
        self._muted = muted
        self._accent = accent
        self._state = 'normal'
        self._popup: tk.Toplevel | None = None
        self._listbox: tk.Listbox | None = None
        self._items: list[str] = []
        self._last_valid = variable.get()

        self.grid_columnconfigure(0, weight=1)
        self._entry = ctk.CTkEntry(
            self,
            textvariable=variable,
            height=height,
            fg_color=surface,
            border_color=border,
            text_color=text_color,
            font=font,
        )
        self._entry.grid(row=0, column=0, sticky='ew')
        self._arrow = ctk.CTkButton(
            self,
            text='▾',
            width=30,
            height=height,
            fg_color=surface,
            hover_color=accent,
            border_width=1,
            border_color=border,
            text_color=text_color,
            font=font,
            command=self._toggle,
        )
        self._arrow.grid(row=0, column=1, padx=(4, 0))

        self._entry.bind('<FocusIn>', self._on_focus_in)
        self._entry.bind('<KeyRelease>', self._on_key)
        self._entry.bind('<Down>', self._on_down)
        self._entry.bind('<Up>', self._on_up)
        self._entry.bind('<Return>', self._on_return)
        self._entry.bind('<Escape>', lambda _event: self._close())
        self._entry.bind('<MouseWheel>', self._on_wheel)
        self._entry.bind('<FocusOut>', lambda _event: self.after(150, self._close_if_unfocused))

    # --- API compatible con CTkComboBox --------------------------------

    def get(self) -> str:
        return self._variable.get()

    def set(self, value: str) -> None:
        self._variable.set(value)
        self._last_valid = value

    def focus_set(self) -> None:  # noqa: N802 - nombre de tkinter
        self._entry.focus_set()

    def configure(self, *args, **kwargs):  # noqa: D401 - firma de tkinter
        state = kwargs.pop('state', None)
        values = kwargs.pop('values', None)
        border_color = kwargs.pop('border_color', None)
        placeholder = kwargs.pop('placeholder', None)
        if args or kwargs:
            return super().configure(*args, **kwargs)
        if values is not None:
            self._values = list(values)
        if placeholder is not None:
            self._placeholder = placeholder
        if border_color is not None:
            self._border = border_color
            self._entry.configure(border_color=border_color)
            self._arrow.configure(border_color=border_color, fg_color=self._surface)
        if state is not None:
            # CTkComboBox llamaba «readonly» al estado usable: acá siempre se
            # puede escribir para buscar, así que solo importa habilitado o no.
            self._state = 'normal' if state in ('normal', 'readonly') else 'disabled'
            entry_state = 'normal' if self._state == 'normal' else 'disabled'
            self._entry.configure(state=entry_state)
            self._arrow.configure(state=self._state)
            if self._state != 'normal':
                self._close()
        return None

    config = configure

    def cget(self, key: str):
        if key == 'state':
            return 'disabled' if self._state == 'disabled' else 'readonly'
        if key == 'values':
            return list(self._values)
        if key == 'placeholder':
            return self._placeholder
        return super().cget(key)

    # --- desplegable ---------------------------------------------------

    def _filtered(self, query: str) -> list[str]:
        needle = _fold(query)
        if not needle or query.strip() == self._placeholder:
            return list(self._values)
        return [value for value in self._values if needle in _fold(value)]

    def _toggle(self) -> None:
        if self._popup is not None:
            self._close()
        else:
            self._open()

    def _open(self) -> None:
        if self._state != 'normal':
            return
        items = [value for value in self._filtered(self._entry.get()) if value != self._placeholder]
        if not items:
            return
        self._items = items
        if self._popup is None:
            self._build_popup()
        elif self._listbox is not None:
            self._listbox.delete(0, tk.END)
        assert self._listbox is not None
        for item in self._items:
            self._listbox.insert(tk.END, item)
        visible = max(1, min(self._rows, len(self._items)))
        row_height = 24
        self._listbox.configure(height=visible)
        width = max(self.winfo_width(), 180)
        height = visible * row_height + 6
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + 2
        popup = self._popup
        assert popup is not None
        popup.geometry(f'{width}x{height}+{x}+{y}')
        popup.deiconify()
        popup.lift()
        self._listbox.selection_clear(0, tk.END)
        self._listbox.selection_set(0)
        self._listbox.activate(0)

    def _build_popup(self) -> None:
        self._popup = tk.Toplevel(self)
        self._popup.overrideredirect(True)
        self._popup.attributes('-topmost', True)
        self._popup.configure(bg=self._border)
        frame = tk.Frame(self._popup, bg=self._surface)
        frame.pack(fill='both', expand=True, padx=1, pady=1)
        frame.bind('<MouseWheel>', self._on_wheel)
        self._listbox = tk.Listbox(
            frame,
            activestyle='none',
            exportselection=False,
            bg=self._surface,
            fg=self._text,
            selectbackground=self._accent,
            selectforeground='#ffffff',
            highlightthickness=0,
            borderwidth=0,
            font=self._font,
        )
        scrollbar = ctk.CTkScrollbar(
            frame,
            command=self._listbox.yview,
            width=12,
            fg_color=self._surface,
            button_color=self._border,
            button_hover_color=self._accent,
        )
        self._listbox.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        self._listbox.pack(side='left', fill='both', expand=True)
        self._listbox.bind('<ButtonRelease-1>', self._on_click)
        self._listbox.bind('<Return>', self._on_return)
        self._listbox.bind('<Escape>', lambda _event: self._close())
        self._listbox.bind('<MouseWheel>', self._on_wheel)
        self._listbox.bind('<Prior>', lambda _event: self._scroll_pages(-1))
        self._listbox.bind('<Next>', lambda _event: self._scroll_pages(1))

    def _scroll_pages(self, direction: int) -> None:
        if self._listbox is not None:
            self._listbox.yview_scroll(direction, 'pages')

    def _close(self) -> None:
        if self._popup is not None:
            self._popup.destroy()
            self._popup = None
            self._listbox = None

    def _close_if_unfocused(self) -> None:
        focused = self.focus_get()
        if focused is not None and self._popup is not None and str(focused).startswith(str(self._popup)):
            return
        if focused is not self._entry and focused is not self._listbox:
            self._close()
            if not self._variable.get().strip():
                self._variable.set(self._placeholder)
                return
            current = self._variable.get()
            if current and current != self._placeholder and current not in self._values:
                # Texto tipeado que no corresponde a ninguna materia: se
                # restaura la última selección válida para no romper el sync.
                self._variable.set(self._last_valid)

    # --- eventos -------------------------------------------------------

    def _on_focus_in(self, _event=None) -> None:
        if self._entry.get() == self._placeholder:
            self._entry.delete(0, tk.END)

    def _on_key(self, event) -> None:
        if event.keysym in ('Up', 'Down', 'Return', 'Escape', 'Tab', 'Prior', 'Next'):
            return
        # El texto de ayuda no es una búsqueda: se borra al primer tipeo.
        if self._entry.get() == self._placeholder:
            self._entry.delete(0, tk.END)
        self._open()

    def _on_down(self, event):
        if self._popup is None:
            self._open()
            return 'break'
        if self._listbox is not None:
            self._listbox.focus_set()
            index = self._listbox.curselection()
            position = (index[0] + 1) if index else 0
            position = min(position, self._listbox.size() - 1)
            self._listbox.selection_clear(0, tk.END)
            self._listbox.selection_set(position)
            self._listbox.activate(position)
            self._listbox.see(position)
        return 'break'

    def _on_up(self, event):
        if self._listbox is not None:
            index = self._listbox.curselection()
            position = (index[0] - 1) if index else 0
            position = max(position, 0)
            self._listbox.selection_clear(0, tk.END)
            self._listbox.selection_set(position)
            self._listbox.activate(position)
            self._listbox.see(position)
        return 'break'

    def _on_return(self, _event=None):
        if self._listbox is not None:
            index = self._listbox.curselection()
            if index:
                self._select(index[0])
                return 'break'
        elif self._items:
            self._select(0)
            return 'break'
        return None

    def _on_click(self, _event=None):
        if self._listbox is not None:
            index = self._listbox.curselection()
            if index:
                self._select(index[0])
        return 'break'

    def _on_wheel(self, event):
        if self._listbox is None:
            return None
        step = -1 if event.delta > 0 else 1
        self._listbox.yview_scroll(step, 'units')
        return 'break'

    def _select(self, index: int) -> None:
        if not (0 <= index < len(self._items)):
            return
        value = self._items[index]
        self._variable.set(value)
        self._last_valid = value
        self._close()
        self._entry.focus_set()
        self._entry.icursor(tk.END)
        if self._command is not None:
            self._command(value)
