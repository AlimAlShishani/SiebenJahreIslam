#!/usr/bin/env python3
"""Lange Rezitationsaufnahmen bereinigen: Gerede, Fehlversuche und zu lange Pausen herausschneiden.

Vorgehen:
  1. Die Aufnahme wird an den Pausen in Sprechstücke zerlegt.
  2. Jedes Stück wird EINZELN von Whisper transkribiert (über die ganze Aufnahme verschluckt Whisper
     Wiederholungen und Gerede oft) und per lokalem Wortabgleich einer Stelle im Korantext zugeordnet.
  3. Stücke ohne erkennbaren Korantext gelten als Gerede → raus. Setzt der Rezitator neu an und liest
     eine Stelle, die ein früheres Stück schon begonnen hat, von deren Anfang (oder früher) noch einmal,
     gilt das frühere Stück als Fehlversuch → raus. Ein Neuansatz nur ein paar Wörter zurück (normales
     Weiterlesen nach einer Pause) bleibt.
  4. Pausen über --max-pause werden auf --pause gekürzt. Geschnitten wird nur in Pausen, mit kurzen
     Überblendungen.

Ergebnis im Ausgabeordner: bereinigt.m4a, schnitte.json (jede Entscheidung, editierbar) und
schnitte.txt (Übersicht). Mit --schnitte schnitte.json werden die (ggf. von Hand korrigierten)
Entscheidungen erneut angewendet, ohne neue Erkennung.

    python3 tools/koran-video/bereinigen.py aufnahme.mp3 --sure 56 --von 1 --bis 96 --ausgabe koran-video-ausgabe/056_001-096
"""

from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

from quran_data import build_segments  # noqa: E402
from timing import SR, detect_silences, load_audio, normalize  # noqa: E402

MIN_STUECK = 0.25      # kürzere Geräusche zwischen Pausen sind kein Sprechstück
PAUSE_ZERLEGEN = 0.35  # an Pausen ab dieser Länge wird zerlegt


def stuecke(audio: np.ndarray) -> list[tuple[float, float]]:
    """Sprechstücke (start, ende) zwischen den Pausen."""
    dauer = len(audio) / SR
    stille, _ = detect_silences(audio, PAUSE_ZERLEGEN)
    out, t = [], 0.0
    for s, e in stille + [(dauer, dauer)]:
        if s - t >= MIN_STUECK:
            out.append((round(t, 2), round(s, 2)))
        t = e
    return out


def transkribieren(audio: np.ndarray, teile: list[tuple[float, float]], modell: str, log=print) -> list[list]:
    """Whisper je Stück (mit etwas Rand), Wörter mit absoluten Zeiten."""
    from faster_whisper import WhisperModel

    m = WhisperModel(modell, device="auto", compute_type="int8")
    out = []
    for i, (a, b) in enumerate(teile):
        a0, b0 = max(0.0, a - 0.15), min(len(audio) / SR, b + 0.15)
        stueck = np.concatenate([audio[int(a0 * SR):int(b0 * SR)], np.zeros(SR // 2, np.float32)])
        segs, _ = m.transcribe(stueck, language="ar", word_timestamps=True, beam_size=5,
                               condition_on_previous_text=False, vad_filter=False)
        woerter = [(w.word.strip(), round(a0 + w.start, 2), round(a0 + w.end, 2)) for s in segs for w in s.words]
        out.append(woerter)
        if (i + 1) % 20 == 0:
            log(f"    {i + 1}/{len(teile)} Stücke transkribiert …")
    return out


def zuordnen(gehoert: str, erwartet: list[str], pos: int) -> tuple[int, int, float] | None:
    """Welche Stelle des Korantexts (erstes, letztes Wort) passt am besten zu den gehörten Buchstaben?

    Verglichen werden ganze Buchstabenfolgen (ohne Leerzeichen) – robust gegen Wörter, die Whisper falsch
    trennt oder verhört („منضود“ → „من ضد“). Gesucht wird um die aktuelle Stelle pos; jedes Wort Abstand
    kostet etwas, damit wiederkehrende Wendungen („أصحاب الميمنة / المشأمة“, „أفرأيتم …“) nicht an eine
    falsche Stelle springen. Rückgabe (von, bis, Ähnlichkeit) oder None."""
    L = len(gehoert)
    if L < 2:
        return None
    best, beste = None, 0.0
    for i in range(max(0, pos - 30), min(len(erwartet), pos + 40)):
        text = ""
        for j in range(i, min(len(erwartet), i + 30)):
            text += erwartet[j]
            if len(text) < .5 * L:
                continue
            if len(text) > 1.7 * L:
                break
            sm = difflib.SequenceMatcher(None, gehoert, text, autojunk=False)
            wert = sm.ratio() - 0.004 * abs(i - pos)
            if wert > beste:
                best, beste = (i, j, round(sm.ratio(), 2)), wert
    return best if best and best[2] >= .55 else None


def analysieren(audio_pfad: str, sure: int, von: int, bis: int, modell: str = "small", cache: Path | None = None,
                log=print) -> dict:
    audio = load_audio(audio_pfad)
    segs = build_segments(sure, von, bis, "ja", "ja", 20)
    erwartet, ids = [], []
    for sg in segs:
        # die Isti'adha hat keine Wort-Einträge, nur Text
        woerter = [w.text for w in sg.words if not w.is_end] or sg.text.split()
        for k, w in enumerate(woerter, 1):
            erwartet.append(normalize(w))
            ids.append(f"{sg.key}:{k}" if sg.kind == "vers" else f"{sg.kind}:{k}")
    roh = None
    if cache and cache.exists():
        roh = json.loads(cache.read_text("utf-8"))
        if roh.get("quelle") != audio_pfad or roh.get("modell") != modell:
            roh = None
    if roh is None:
        teile = stuecke(audio)
        log(f"  {len(teile)} Sprechstücke, transkribiere einzeln …")
        roh = {"quelle": audio_pfad, "modell": modell, "teile": teile, "texte": transkribieren(audio, teile, modell, log)}
        if cache:
            cache.write_text(json.dumps(roh, ensure_ascii=False), "utf-8")
    pos, ergebnis = 0, []
    for (a, b), woerter in zip(roh["teile"], roh["texte"]):
        e = {"start": a, "ende": b, "text": " ".join(w for w, _, _ in woerter)}
        z = zuordnen("".join(normalize(w) for w, _, _ in woerter), erwartet, pos)
        if z:
            e.update(von=z[0], bis=z[1], aehnlich=z[2], stelle=f"{ids[z[0]]} – {ids[z[1]]}")
            pos = z[1] + 1
        ergebnis.append(e)
    return {"quelle": audio_pfad, "dauer": round(len(audio) / SR, 2), "woerter": ids, "stuecke": ergebnis}


def entscheiden(analyse: dict, max_pause: float, pause: float) -> dict:
    """Behalten/Schneiden je Stück (mit Grund) und die gekürzten Pausen."""
    st = analyse["stuecke"]
    for e in st:
        e["behalten"], e["grund"] = True, ""
        if "von" not in e:
            e["behalten"], e["grund"] = False, "kein Korantext erkannt (Gerede/Geräusch)"
    behalten = []
    for i, e in enumerate(st):
        if not e["behalten"]:
            continue
        # früherer Versuch, der an derselben Stelle oder später begann → Fehlversuch, der neue ersetzt ihn
        while behalten and st[behalten[-1]]["von"] >= e["von"]:
            alt = st[behalten.pop()]
            alt["behalten"], alt["grund"] = False, f"Neuansatz bei {e['start']:.1f} s liest dieselbe Stelle noch einmal (Fehlversuch)"
        if behalten and e["bis"] <= st[behalten[-1]]["bis"] and e["von"] > st[behalten[-1]]["von"]:
            e["behalten"], e["grund"] = False, "nur Wiederholung schon gelesener Wörter"
            continue
        behalten.append(i)
    return {"max_pause": max_pause, "pause": pause, **analyse}


def anwenden(schnitte: dict, quelle: str, ziel: Path, ueberblendung: float = 0.04) -> list[tuple[float, float]]:
    """Schneidet die behaltenen Stücke heraus, kürzt Pausen und schreibt die bereinigte Datei.
    Rückgabe: die behaltenen Bereiche der Originalaufnahme."""
    st = [e for e in schnitte["stuecke"] if e["behalten"]]
    mp, p = schnitte["max_pause"], schnitte["pause"]
    bereiche = []
    for k, e in enumerate(st):
        a, b = e["start"], e["ende"]
        vor = (a - st[k - 1]["ende"]) if k else a
        nach = (st[k + 1]["start"] - b) if k + 1 < len(st) else schnitte["dauer"] - b
        # die halbe Pause vor/nach dem Stück behalten, höchstens p/2 (natürlicher Atem, kein Abschneiden)
        rand_vor = min(vor / 2, p / 2) if vor > mp else vor / 2
        rand_nach = min(nach / 2, p / 2) if nach > mp else nach / 2
        if k == 0:
            rand_vor = min(a, .3)
        if k + 1 == len(st):
            rand_nach = min(nach, .6)
        bereiche.append((round(a - rand_vor, 3), round(b + rand_nach, 3)))
    # zusammenhängende Bereiche verschmelzen (dort wurde nichts geschnitten)
    zus = []
    for a, b in bereiche:
        if zus and a - zus[-1][1] < .02:
            zus[-1] = (zus[-1][0], b)
        else:
            zus.append((a, b))
    filt, labels = [], []
    for i, (a, b) in enumerate(zus):
        f = ueberblendung
        filt.append(f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,afade=t=in:d={f},"
                    f"afade=t=out:st={max(0, b - a - f):.3f}:d={f}[s{i}]")
        labels.append(f"[s{i}]")
    filt.append("".join(labels) + f"concat=n={len(labels)}:v=0:a=1[out]")
    skript = ziel.with_suffix(".filter.txt")
    skript.write_text(";\n".join(filt), "utf-8")
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-i", quelle, "-filter_complex_script", str(skript),
                    "-map", "[out]", "-c:a", "aac", "-b:a", "192k", str(ziel)], check=True)
    skript.unlink()
    return zus


def uebersicht(schnitte: dict, zus: list[tuple[float, float]]) -> str:
    def mmss(t):
        return f"{int(t // 60)}:{t % 60:05.2f}"
    zeilen = [f"Quelle: {schnitte['quelle']}  ({mmss(schnitte['dauer'])})",
              f"Bereinigt: {mmss(sum(b - a for a, b in zus))}  –  Pausen über {schnitte['max_pause']} s auf {schnitte['pause']} s gekürzt", ""]
    for e in schnitte["stuecke"]:
        mark = "   " if e["behalten"] else "✂  "
        stelle = e.get("stelle", "—")
        zeilen.append(f"{mark}{mmss(e['start'])}–{mmss(e['ende'])}  {stelle:<22} {e['text'][:60]}"
                      + (f"\n       → {e['grund']}" if not e["behalten"] else ""))
    return "\n".join(zeilen) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("audio")
    p.add_argument("--sure", type=int, required=True)
    p.add_argument("--von", type=int, required=True)
    p.add_argument("--bis", type=int, required=True)
    p.add_argument("--ausgabe", type=Path, required=True)
    p.add_argument("--max-pause", type=float, default=1.4, help="Pausen darüber werden gekürzt (Standard 1.4 s)")
    p.add_argument("--pause", type=float, default=0.9, help="…auf diese Länge (Standard 0.9 s)")
    p.add_argument("--modell", default="small")
    p.add_argument("--schnitte", type=Path, help="vorhandene schnitte.json anwenden (keine neue Erkennung)")
    a = p.parse_args(argv)
    a.ausgabe.mkdir(parents=True, exist_ok=True)
    if a.schnitte:
        schnitte = json.loads(a.schnitte.read_text("utf-8"))
        schnitte["max_pause"], schnitte["pause"] = a.max_pause, a.pause
    else:
        print("Analysiere die Aufnahme …")
        schnitte = entscheiden(analysieren(a.audio, a.sure, a.von, a.bis, a.modell, a.ausgabe / "transkript_stuecke.json"),
                               a.max_pause, a.pause)
    (a.ausgabe / "schnitte.json").write_text(json.dumps(schnitte, ensure_ascii=False, indent=1), "utf-8")
    zus = anwenden(schnitte, a.audio, a.ausgabe / "bereinigt.m4a")
    txt = uebersicht(schnitte, zus)
    (a.ausgabe / "schnitte.txt").write_text(txt, "utf-8")
    print(txt)


if __name__ == "__main__":
    main()
