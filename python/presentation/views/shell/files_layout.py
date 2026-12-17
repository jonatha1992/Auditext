"""Ajuste responsivo en 1 o 2 columnas de la pestaña Archivos."""

from __future__ import annotations

import tkinter as tk


def bind_responsive_layout(ventana, view_archivos, refs: dict) -> None:
    last_width = [0]
    resize_after_id = [None]

    columns_frame = refs["columns_frame"]
    left_col = refs["left_col"]
    right_col = refs["right_col"]
    card_options = refs["card_options"]
    label_entrada = refs["label_entrada"]
    combobox_idioma_entrada = refs["combobox_idioma_entrada"]
    label_salida = refs["label_salida"]
    combobox_idioma_salida = refs["combobox_idioma_salida"]
    check_timestamps = refs["check_timestamps"]
    buttons_frame = refs["buttons_frame"]
    boton_seleccionar = refs["boton_seleccionar"]
    boton_borrar = refs["boton_borrar"]
    boton_transcribir = refs["boton_transcribir"]
    boton_resumir = refs["boton_resumir"]
    boton_exportar = refs["boton_exportar"]
    boton_limpiar = refs["boton_limpiar"]

    option_widgets = (
        label_entrada,
        combobox_idioma_entrada,
        label_salida,
        combobox_idioma_salida,
        check_timestamps,
    )
    action_buttons = (
        boton_seleccionar,
        boton_borrar,
        boton_transcribir,
        boton_resumir,
        boton_exportar,
        boton_limpiar,
    )

    def apply_layout(new_width: int) -> None:
        resize_after_id[0] = None
        if new_width == last_width[0]:
            return
        last_width[0] = new_width

        left_col.pack_forget()
        right_col.pack_forget()
        for widget in option_widgets:
            widget.grid_forget()

        if new_width < 850:
            left_col.configure(width=new_width - 48, height=180)
            left_col.pack(side=tk.TOP, fill=tk.BOTH, expand=False, pady=(0, 10))
            right_col.pack(side=tk.TOP, fill=tk.BOTH, expand=True, pady=(10, 0))

            label_entrada.grid(row=0, column=0, padx=16, pady=(8, 2), sticky=tk.W)
            combobox_idioma_entrada.grid(row=1, column=0, padx=16, pady=(0, 6), sticky=tk.W)
            label_salida.grid(row=2, column=0, padx=16, pady=(6, 2), sticky=tk.W)
            combobox_idioma_salida.grid(row=3, column=0, padx=16, pady=(0, 6), sticky=tk.W)
            check_timestamps.grid(row=5, column=0, padx=16, pady=(4, 12), sticky=tk.W)

            card_options.grid_columnconfigure(0, weight=1)
            card_options.grid_columnconfigure(1, weight=0)
            card_options.grid_columnconfigure(2, weight=0)

            for btn in action_buttons:
                btn.pack_forget()
            boton_seleccionar.grid(row=0, column=1, padx=6, pady=4)
            boton_borrar.grid(row=0, column=2, padx=6, pady=4)
            boton_transcribir.grid(row=0, column=3, padx=6, pady=4)
            boton_resumir.grid(row=1, column=1, padx=6, pady=4)
            boton_limpiar.grid(row=1, column=2, padx=6, pady=4)
            boton_exportar.grid(row=1, column=3, padx=6, pady=4)

            for col, weight in ((0, 1), (1, 0), (2, 0), (3, 0), (4, 1)):
                buttons_frame.grid_columnconfigure(col, weight=weight)
            return

        left_col.configure(width=340, height=columns_frame.winfo_height())
        left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=False, padx=(0, 12))
        right_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 0))

        label_entrada.grid(row=0, column=0, padx=(16, 4), pady=(8, 2), sticky=tk.W)
        combobox_idioma_entrada.grid(row=1, column=0, padx=(16, 12), pady=(0, 12), sticky=tk.W)
        label_salida.grid(row=0, column=1, padx=(4, 4), pady=(8, 2), sticky=tk.W)
        combobox_idioma_salida.grid(row=1, column=1, padx=(4, 12), pady=(0, 12), sticky=tk.W)
        check_timestamps.grid(row=1, column=2, padx=(32, 16), pady=(4, 12), sticky=tk.E)

        card_options.grid_columnconfigure(0, weight=0)
        card_options.grid_columnconfigure(1, weight=0)
        card_options.grid_columnconfigure(2, weight=1)

        for btn in action_buttons:
            btn.grid_forget()
        boton_seleccionar.pack(side=tk.LEFT, padx=(0, 8))
        boton_borrar.pack(side=tk.LEFT, padx=(0, 8))
        boton_transcribir.pack(side=tk.LEFT, padx=(0, 8))
        boton_resumir.pack(side=tk.LEFT, padx=(0, 8))
        boton_exportar.pack(side=tk.RIGHT, padx=(8, 0))
        boton_limpiar.pack(side=tk.RIGHT)

        for col in range(5):
            buttons_frame.grid_columnconfigure(col, weight=0)

    def on_view_configure(event) -> None:
        if event.widget != view_archivos or event.width < 400:
            return
        if resize_after_id[0] is not None:
            ventana.after_cancel(resize_after_id[0])
        resize_after_id[0] = ventana.after(150, lambda w=event.width: apply_layout(w))

    view_archivos.bind("<Configure>", on_view_configure)
