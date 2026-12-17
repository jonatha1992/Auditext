"""Tokens de diseño de Auditext (ver DESIGN.md). Sin dependencias de la app."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Paleta:
    bg: str
    sidebar: str
    surface: str
    sunken: str
    line: str
    text: str
    muted: str
    faint: str
    accent: str
    accent_hover: str
    on_accent: str
    danger: str
    warn: str
    ok: str
    sel: str


OSCURO = Paleta(
    bg="#121316", sidebar="#0E0F11", surface="#1A1B1F", sunken="#0F1012",
    line="#2B2D33", text="#ECEDEF", muted="#A3A6AD", faint="#8A8D95",
    accent="#3DB58C", accent_hover="#52C79D", on_accent="#07140F",
    danger="#F2666F", warn="#E4A94B", ok="#3DB58C", sel="#1E2A26",
)

CLARO = Paleta(
    bg="#F5F5F2", sidebar="#ECECE8", surface="#FFFFFF", sunken="#EFEFEB",
    line="#D9D9D3", text="#18191C", muted="#51545B", faint="#62656C",
    accent="#17775A", accent_hover="#10624A", on_accent="#FFFFFF",
    danger="#B42332", warn="#8A5A00", ok="#17775A", sel="#DCEDE6",
)

FUENTES = ("Segoe UI Variable Text", "Segoe UI")
ICONOS = "Segoe MDL2 Assets"

# Escala tipográfica (px de diseño, CTk escala por DPI): nombre -> (tamaño, peso)
TIPO = {
    "display": (22, "bold"), "titulo": (17, "bold"), "cuerpo": (14, "normal"),
    "respuesta": (19, "normal"), "etiqueta": (12, "bold"), "chico": (12, "normal"),
}
ESPACIO = {"xs": 4, "s": 8, "m": 12, "l": 16, "xl": 24, "xxl": 32}
RADIO = {"control": 6, "panel": 0, "punto": 4}


def _lin(c: int) -> float:
    v = c / 255
    return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4


def luminancia(hexa: str) -> float:
    r, g, b = (int(hexa[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contraste(a: str, b: str) -> float:
    la, lb = sorted((luminancia(a), luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


PARES = [
    ("text", "bg"), ("text", "surface"), ("muted", "bg"), ("muted", "surface"),
    ("faint", "bg"), ("faint", "surface"), ("accent", "bg"), ("accent", "surface"),
    ("on_accent", "accent"), ("danger", "bg"), ("danger", "surface"),
    ("warn", "bg"), ("text", "sunken"), ("muted", "sunken"), ("muted", "sidebar"),
    ("accent", "sunken"), ("text", "sel"),
]

if __name__ == "__main__":
    for nombre, p in (("oscuro", OSCURO), ("claro", CLARO)):
        print(nombre)
        for fg, bg in PARES:
            r = contraste(getattr(p, fg), getattr(p, bg))
            print(f"  {fg:10s}/{bg:8s} {r:5.2f} {'OK' if r >= 4.5 else 'FALLA'}")
