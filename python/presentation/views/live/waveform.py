"""Ecualizador de barras y línea de tiempo en vivo sobre Canvas."""

from __future__ import annotations

import random
import time

from design.tokens import FUENTES, OSCURO

P = OSCURO


def _canvas_origin(frame, canvas_width: int | None = None) -> tuple[float, float]:
    w = canvas_width if canvas_width is not None else frame.wave_canvas.winfo_width()
    if w < 10:
        w = 500
    total_width = frame.num_bars * frame.bar_width + (frame.num_bars - 1) * frame.bar_gap
    return (w - total_width) / 2, total_width


def init_wave_bars(frame, canvas_width: int | None = None) -> None:
    frame.wave_canvas.delete("all")
    frame.bar_ids = []
    w = canvas_width if canvas_width is not None else frame.wave_canvas.winfo_width()
    if w < 10:
        w = 500

    frame.bar_width = 6
    frame.bar_gap = 3
    visible_w = w - 48
    frame.num_bars = max(20, visible_w // (frame.bar_width + frame.bar_gap))
    frame.worker.num_bars = frame.num_bars

    center_y = 45
    start_x, total_width = _canvas_origin(frame, w)

    frame.wave_canvas.create_line(
        start_x, center_y, start_x + total_width, center_y,
        fill=P.surface, width=1, dash=(2, 2),
    )
    for i in range(frame.num_bars):
        x0 = start_x + i * (frame.bar_width + frame.bar_gap)
        x1 = x0 + frame.bar_width
        bar_id = frame.wave_canvas.create_rectangle(
            x0, center_y - 2, x1, center_y + 2, fill=P.accent, outline="", tags=f"bar_{i}"
        )
        frame.bar_ids.append(bar_id)

    frame.wave_canvas.create_line(
        start_x, 22, start_x, 68, fill=P.danger, width=3, tags="playhead"
    )
    frame._draw_timeline(0.0)


def draw_timeline(frame, elapsed: float) -> None:
    frame.wave_canvas.delete("timeline")
    start_x, _ = _canvas_origin(frame)

    duration_on_screen = frame.num_bars * 0.15
    base_time = 0.0 if elapsed < duration_on_screen else elapsed - duration_on_screen

    start_second = int(base_time // 2) * 2
    if start_second < base_time:
        start_second += 2.0

    ticks = []
    t_val = start_second
    while True:
        idx = int((t_val - base_time) / 0.15)
        if idx >= frame.num_bars:
            break
        if idx >= 0:
            ticks.append((idx, t_val))
        t_val += 2.0

    for idx, t_val in ticks:
        if idx < frame.num_bars:
            x = start_x + idx * (frame.bar_width + frame.bar_gap) + frame.bar_width / 2
            mins = int(t_val // 60)
            secs = int(t_val % 60)
            hundredths = int((t_val * 100) % 100)
            frame.wave_canvas.create_line(x, 2, x, 8, fill=P.line, width=1, tags="timeline")
            frame.wave_canvas.create_text(
                x, 15, text=f"{mins:02d}:{secs:02d}.{hundredths:02d}",
                font=(FUENTES[0], 8, "bold"), fill=P.muted, tags="timeline",
            )


def animate_wave(frame) -> None:
    center_y = 45
    if not frame.is_animating:
        for bar_id in frame.bar_ids:
            coords = frame.wave_canvas.coords(bar_id)
            if coords:
                x0, _, x1, _ = coords
                frame.wave_canvas.coords(bar_id, x0, center_y - 2, x1, center_y + 2)
        start_x, _ = _canvas_origin(frame)
        frame.wave_canvas.coords("playhead", start_x, 22, start_x, 68)
        frame._draw_timeline(0.0)
        return

    if getattr(frame.worker, "_source_type", None) in {"google_stt", "windows_stt"}:
        if not hasattr(frame, "_fake_history") or len(frame._fake_history) != frame.num_bars:
            frame._fake_history = [0.0] * frame.num_bars
            frame._fake_playhead = min(getattr(frame, "_fake_playhead", 0), frame.num_bars - 1)
            frame._fake_counter = 0
            frame._fake_elapsed = getattr(frame, "_fake_elapsed", 0.0)

        frame._fake_counter += 1
        if frame._fake_counter >= 3:
            frame._fake_counter = 0
            frame._fake_elapsed += 0.15
            sim_val = random.uniform(0.3, 0.9) if random.random() < 0.15 else 0.0
            idx = frame._fake_playhead
            if idx < frame.num_bars - 1:
                frame._fake_history[idx] = sim_val
                frame._fake_playhead += 1
            else:
                frame._fake_history = frame._fake_history[1:] + [sim_val]
                frame._fake_playhead = frame.num_bars - 1

        bands = frame._fake_history
        playhead_idx = frame._fake_playhead
        elapsed = frame._fake_elapsed
    else:
        bands = getattr(frame.worker, "last_bands", None) or [0.0] * frame.num_bars
        playhead_idx = getattr(frame.worker, "playhead_index", 0) or 0
        elapsed = 0.0
        if frame.is_animating and getattr(frame.worker, "start_time", None):
            elapsed = time.time() - frame.worker.start_time

    for i, bar_id in enumerate(frame.bar_ids):
        band_val = bands[i] if i < len(bands) else 0.0
        bar_h = 4 + random.randint(0, 1) if band_val < 0.02 else 4 + int(band_val * 40)
        y0 = center_y - (bar_h / 2)
        y1 = center_y + (bar_h / 2)
        coords = frame.wave_canvas.coords(bar_id)
        if coords:
            x0, _, x1, _ = coords
            frame.wave_canvas.coords(bar_id, x0, y0, x1, y1)

    start_x, _ = _canvas_origin(frame)
    x_playhead = start_x + playhead_idx * (frame.bar_width + frame.bar_gap) + frame.bar_width / 2
    frame.wave_canvas.coords("playhead", x_playhead, 22, x_playhead, 68)
    frame._draw_timeline(elapsed)
    frame.after(50, frame._animate_wave)
