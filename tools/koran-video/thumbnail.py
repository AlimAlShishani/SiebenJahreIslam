"""Thumbnail zum Video: schwarz, Surenname als Kalligrafie, Umschrift + Übersetzung, ganz unten der Kanalname.

Die Kalligrafie kommt aus dem Surennamen-Font von quran.com (sura_names.ttf): jede Sure ist darin
ein eigenes Zeichen (U+E001 … U+E114, die Nummer steht dezimal in den Hex-Ziffern, also Sure 56 = U+E056),
U+E000 ist das Wort „سورة“.

Wird von koran_video.py nach jedem Video erzeugt (thumbnail.png im Ausgabeordner). Einzeln:
  python3 tools/koran-video/thumbnail.py --sure 56 --format 16:9 --ausgabe koran-video-ausgabe/056_001-096
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))

from quran_data import CACHE_DIR, _get, chapter_info  # noqa: E402
from render import FORMATS, Renderer, Style, _save  # noqa: E402

SURENNAMEN_URL = "https://verses.quran.foundation/fonts/quran/surah-names/v1/sura_names.ttf"
KANAL = "Alim Al-Shishani"


def surennamen_font() -> Path:
    path = CACHE_DIR / "fonts" / "surennamen" / "sura_names.ttf"
    if not path.exists() or path.stat().st_size == 0:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        tmp.write_bytes(_get(SURENNAMEN_URL, binary=True))
        tmp.replace(path)
    return path


def _zeichen(surah: int) -> str:
    return chr(0xE000 + int(str(surah), 16))


def _gesperrt(draw: ImageDraw.ImageDraw, text: str, font, mitte_x: float, y: float, sperrung: float, fill) -> None:
    """Text mit etwas Buchstabenabstand zentriert zeichnen."""
    breiten = [font.getlength(c) for c in text]
    gesamt = sum(breiten) + sperrung * (len(text) - 1)
    x = mitte_x - gesamt / 2
    for c, b in zip(text, breiten):
        draw.text((x, y), c, font=font, fill=fill)
        x += b + sperrung


def make_thumbnail(path: Path, surah: int, size: tuple[int, int], uebersetzung: str | None = None,
                   kanal: str = KANAL, glow: float = 0.35, schrift: str = "marcellus") -> Path:
    """Schreibt das Thumbnail als PNG. uebersetzung: Bedeutung des Surennamens (Standard: englisch von quran.com)."""
    W, H = size
    info = chapter_info(surah)
    umschrift = f"Surah {info['name_simple']}"
    bedeutung = uebersetzung if uebersetzung is not None else info.get("translated_name", {}).get("name", "")

    style = Style(width=W, height=H, glow=glow, glow_sauber=True, translation_font=schrift)
    rnd = Renderer(style)
    unit = style.unit
    quer = W >= H

    # Kalligrafie: links der Name, rechts „سورة“ (von rechts nach links gelesen: سورة الواقعة)
    name, sura = _zeichen(surah), "\ue000"
    max_b = W * (0.66 if quer else 0.84)
    max_h = H * (0.30 if quer else 0.17)
    groesse = int(unit * 0.25)
    for _ in range(3):
        f = ImageFont.truetype(str(surennamen_font()), groesse)
        bn, bs = f.getbbox(name), f.getbbox(sura)
        luecke = groesse * 0.12
        breite = (bn[2] - bn[0]) + luecke + (bs[2] - bs[0])
        hoehe = max(bn[3], bs[3]) - min(bn[1], bs[1])
        faktor = min(max_b / breite, max_h / hoehe)
        if 0.97 < faktor < 1.03:
            break
        groesse = int(groesse * faktor)

    gr_um = int(unit * 0.048)
    gr_be = int(unit * 0.032)
    f_um, f_be = rnd.latin(gr_um), rnd.latin(gr_be)
    abstand1 = int(unit * 0.045)   # Kalligrafie → Umschrift
    abstand2 = int(gr_um * 0.55)   # Umschrift → Bedeutung
    bb_um, bb_be = f_um.getbbox(umschrift), f_be.getbbox(bedeutung or "x")
    h_um = bb_um[3] - bb_um[1]
    h_be = (bb_be[3] - bb_be[1]) if bedeutung else 0
    block = hoehe + abstand1 + h_um + (abstand2 + h_be if bedeutung else 0)
    top = int((H - block) / 2 - H * 0.03)

    ebene = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ebene)
    oben = min(bn[1], bs[1])
    x = (W - breite) / 2
    d.text((x - bn[0], top - oben), name, font=f, fill=(255, 255, 255, 255))
    d.text((x + (bn[2] - bn[0]) + luecke - bs[0], top - oben), sura, font=f, fill=(255, 255, 255, 255))
    # getbbox enthält auch den leeren Vorschub der Zeichen: nach der sichtbaren Tinte mittig rücken
    tinte = ebene.getbbox()
    if tinte:
        versatz = round((W - tinte[0] - tinte[2]) / 2)
        mittig = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        mittig.paste(ebene, (versatz, 0))
        ebene = mittig
    tmp = path.with_name(path.stem + "_ebene.png")
    _save(ebene, tmp, False, glow, "#FFFFFF", unit, sauber=True)
    bild = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    bild = Image.alpha_composite(bild, Image.open(tmp))
    tmp.unlink()

    d = ImageDraw.Draw(bild)
    y = top + hoehe + abstand1
    d.text(((W - f_um.getlength(umschrift)) / 2, y - bb_um[1]), umschrift, font=f_um, fill=(255, 255, 255, 255))
    if bedeutung:
        y += h_um + abstand2
        d.text(((W - f_be.getlength(bedeutung)) / 2, y - bb_be[1]), bedeutung, font=f_be, fill=(175, 175, 175, 255))

    if kanal:
        f_ka = rnd.latin(int(unit * 0.024))
        bb = f_ka.getbbox(kanal)
        unten = H * (0.93 if quer else 0.90)   # 9:16: etwas höher, damit TikTok/Reels-Leisten es nicht verdecken
        _gesperrt(d, kanal, f_ka, W / 2, unten - (bb[3] - bb[1]) - bb[1], unit * 0.003, (140, 140, 140, 255))

    path.parent.mkdir(parents=True, exist_ok=True)
    bild.convert("RGB").save(path, optimize=True)
    return path


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sure", type=int, required=True)
    p.add_argument("--format", choices=list(FORMATS), default="16:9")
    p.add_argument("--ausgabe", type=Path, required=True, help="Ordner, in den thumbnail.png geschrieben wird")
    p.add_argument("--sure-uebersetzung", help="Bedeutung des Surennamens (Standard: englisch von quran.com)")
    p.add_argument("--kanal", default=KANAL, help=f"Kanalname ganz unten (Standard: {KANAL}; leer = keiner)")
    p.add_argument("--glow", type=float, default=0.35)
    args = p.parse_args()
    out = make_thumbnail(args.ausgabe / "thumbnail.png", args.sure, FORMATS[args.format], args.sure_uebersetzung, args.kanal,
                         args.glow)
    print(out)


if __name__ == "__main__":
    main()
