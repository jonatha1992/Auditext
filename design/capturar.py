"""Captura el modelo HTML con Chrome headless: python design/capturar.py"""
import subprocess
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
for tema in ("oscuro", "claro"):
    for w, h in ((1366, 768), (1024, 640)):
        out = AQUI / "capturas" / f"entrevista_{tema}_{w}x{h}.png"
        url = AQUI.joinpath("entrevista_modelo.html").as_uri() + f"#{tema}"
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", f"--window-size={w},{h}",
                        "--hide-scrollbars", f"--screenshot={out}", url], check=True, timeout=60)
        print(out)
