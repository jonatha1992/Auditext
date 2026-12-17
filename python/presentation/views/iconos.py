"""Íconos de trazo (Segoe MDL2 Assets) para la UI de escritorio. Sin emojis."""
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

import customtkinter as ctk

FUENTE_MDL2 = "C:/Windows/Fonts/segmdl2.ttf"

# Glifos usados en la app (DESIGN.md §1: íconos de trazo, cero emojis)
CARPETA = "\ue8b7"
SUBIR = "\ue898"
DESCARGAR = "\ue896"
MICROFONO = "\ue720"
ENTREVISTA = "\ue9d9"
HISTORIAL = "\ue81c"
AJUSTES = "\ue713"
REPRODUCIR = "\ue768"
PAUSA = "\ue769"
DETENER = "\ue71a"
COPIAR = "\ue8c8"
EXPORTAR = "\uede1"
BUSCAR = "\ue721"
GLOBO = "\ue774"
PAGINA = "\ue7c3"
BOMBILLA = "\ue945"
ADVERTENCIA = "\ue7ba"
ERROR = "\ue783"
INFO = "\ue946"
CERRAR = "\ue711"
PAPELERA = "\ue74d"
RECARGAR = "\ue72c"
CHECK = "\ue73e"
MENU = "\ue700"
AUDIO = "\ue8d6"
IDIOMA = "\ue8c1"


@lru_cache(maxsize=256)
def icono(glifo: str, color: str, tam: int = 16) -> ctk.CTkImage:
    """CTkImage con un glifo de Segoe MDL2 en el color pedido (cacheado)."""
    lado = tam + 8
    lienzo = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
    ImageDraw.Draw(lienzo).text(
        (lado / 2, lado / 2), glifo, font=ImageFont.truetype(FUENTE_MDL2, tam),
        fill=color, anchor="mm",
    )
    return ctk.CTkImage(light_image=lienzo, dark_image=lienzo, size=(lado, lado))
