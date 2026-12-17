"""Layout responsivo de 1 y 2 columnas para la vista Historial."""

from __future__ import annotations

import tkinter as tk


def apply_historial_layout(frame, new_w: int) -> None:
    frame._resize_after_id = None
    if new_w == frame.last_historial_width[0]:
        return
    frame.last_historial_width[0] = new_w

    buttons = (
        frame.btn_rename,
        frame.btn_copy_text,
        frame.btn_copy_summary,
        frame.btn_export,
        frame.btn_delete,
    )
    frame.left_col.pack_forget()
    frame.right_col.pack_forget()
    frame.pane_text.pack_forget()
    frame.pane_summary.pack_forget()

    if new_w < 850:
        frame.left_col.configure(width=new_w - 48, height=180)
        frame.left_col.pack(side=tk.TOP, fill=tk.BOTH, expand=False, pady=(0, 10))
        frame.right_col.pack(side=tk.TOP, fill=tk.BOTH, expand=True, pady=(10, 0))

        frame.pane_text.pack(side=tk.TOP, fill=tk.BOTH, expand=True, pady=(0, 8))
        frame.pane_summary.pack(side=tk.TOP, fill=tk.BOTH, expand=True, pady=(8, 0))

        for btn in buttons:
            btn.pack_forget()
        frame.btn_rename.grid(row=0, column=1, padx=6, pady=4)
        frame.btn_copy_text.grid(row=0, column=2, padx=6, pady=4)
        frame.btn_copy_summary.grid(row=0, column=3, padx=6, pady=4)
        frame.btn_export.grid(row=1, column=1, padx=6, pady=4)
        frame.btn_delete.grid(row=1, column=2, columnspan=2, padx=6, pady=4)

        for col, weight in ((0, 1), (1, 0), (2, 0), (3, 0), (4, 1)):
            frame.action_row.grid_columnconfigure(col, weight=weight)
    else:
        master_height = frame.left_col.master.winfo_height() if frame.left_col.master else 500
        if master_height < 50:
            master_height = 500
        frame.left_col.configure(width=260, height=master_height)
        frame.left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=False, padx=(0, 14))
        frame.right_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        frame.pane_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))
        frame.pane_summary.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0))

        for btn in buttons:
            btn.grid_forget()
        frame.btn_rename.pack(side=tk.LEFT, padx=(0, 4))
        frame.btn_copy_text.pack(side=tk.LEFT, padx=(0, 4))
        frame.btn_copy_summary.pack(side=tk.LEFT, padx=(0, 4))
        frame.btn_export.pack(side=tk.LEFT, padx=(0, 4))
        frame.btn_delete.pack(side=tk.RIGHT)

        for col in range(5):
            frame.action_row.grid_columnconfigure(col, weight=0)
