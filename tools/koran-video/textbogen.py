"""Kontaktbogen aller Textbilder (Arabisch + Übersetzung) eines Videos – vor dem Liefern ansehen.

    python3 tools/koran-video/textbogen.py koran-video-ausgabe/<ordner> [--ausgabe <ordner>] [--je 85]

Liest die PNGs aus capcut/arabisch und capcut/uebersetzung; sie liegen schon kurz nach Beginn des Renderns da.
So fällt sofort auf, wenn eine Teil-Übersetzung nicht zum arabischen Teil passt oder Zeichen fehlen.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw


def bogen(ordner: Path, ausgabe: Path, je: int = 85) -> list[Path]:
    capcut = ordner / "capcut"
    nummer = lambda p: int(p.name.split("_")[0])
    arabisch = sorted((capcut / "arabisch").glob("*.png"), key=nummer)
    ausgabe.mkdir(parents=True, exist_ok=True)
    fertig = []
    for k in range(0, len(arabisch), je):
        bilder = []
        for p in arabisch[k:k + je]:
            ebene = Image.open(p).convert("RGBA")
            W, H = ebene.size
            bild = Image.new("RGBA", (W, H), (0, 0, 0, 255))
            bild.alpha_composite(ebene)
            tr = capcut / "uebersetzung" / p.name
            if tr.exists():
                bild.alpha_composite(Image.open(tr).convert("RGBA"))
            oben, unten, breite = (0.28, 0.72, 390) if W > H else (0.33, 0.69, 215)
            bild = bild.crop((0, int(H * oben), W, int(H * unten))).convert("RGB")
            bild = bild.resize((breite, int(bild.height * breite / W)), Image.LANCZOS)
            ImageDraw.Draw(bild).text((4, 2), p.stem.split("_", 2)[-1], fill=(255, 200, 0))
            bilder.append(bild)
        b, h = bilder[0].width + 4, bilder[0].height + 4
        spalten = max(1, 1960 // b)
        blatt = Image.new("RGB", (spalten * b, -(-len(bilder) // spalten) * h), (70, 70, 70))
        for i, bild in enumerate(bilder):
            blatt.paste(bild, ((i % spalten) * b, (i // spalten) * h))
        ziel = ausgabe / f"textbogen_{k // je + 1}.png"
        blatt.save(ziel)
        fertig.append(ziel)
    return fertig


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ordner", type=Path)
    ap.add_argument("--ausgabe", type=Path, help="Standard: der Ordner selbst")
    ap.add_argument("--je", type=int, default=85, help="Bilder pro Bogen")
    a = ap.parse_args()
    for z in bogen(a.ordner, a.ausgabe or a.ordner, a.je):
        print(z)
