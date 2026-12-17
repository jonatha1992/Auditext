"""Estilos de botón del DESIGN.md (sección Componentes), en un solo lugar.

Antes cada botón elegía su color a mano: secundarios que se ponían verdes al
pasar el mouse, texto blanco sobre el verde de acento y «Detener» relleno de
rojo. Cuatro jerarquías y nada más.
"""
from design.tokens import FUENTES, OSCURO as P

_BASE = {
    "corner_radius": 6,
    "font": (FUENTES[0], 11, "bold"),
    "text_color_disabled": P.muted,
}

# Una sola por pantalla: la acción que hace avanzar.
PRIMARIO = {
    **_BASE,
    "fg_color": P.accent,
    "hover_color": P.accent_hover,
    "text_color": P.on_accent,
    "border_width": 0,
}

SECUNDARIO = {
    **_BASE,
    "font": (FUENTES[0], 11),
    "fg_color": P.surface,
    "hover_color": P.sunken,
    "text_color": P.text,
    "border_width": 1,
    "border_color": P.line,
}

TERCIARIO = {
    **_BASE,
    "font": (FUENTES[0], 11),
    "fg_color": "transparent",
    "hover_color": P.surface,
    "text_color": P.muted,
    "border_width": 0,
}

PELIGRO = {
    **_BASE,
    "fg_color": P.surface,
    "hover_color": P.sunken,
    "text_color": P.danger,
    "border_width": 1,
    "border_color": P.danger,
}
