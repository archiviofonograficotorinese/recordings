#!/usr/bin/env python3
"""Allinea il catalogo (dati.js) alle playlist del canale YouTube.

  aggiorna.py controlla              elenca playlist nuove e sparite
  aggiorna.py aggiungi ID [opzioni]  crea scheda e copertina di una playlist
  aggiorna.py anteprima ID --audio FILE --brano TITOLO [--da SECONDI]
                                     crea i 30 secondi da un file audio locale

Richiede yt-dlp e pillow (requirements.txt) e, per le anteprime, ffmpeg.
Legge solo le pagine pubbliche delle playlist, non scarica audio da YouTube.
"""
import argparse, array, io, json, re, subprocess, sys, unicodedata, urllib.request
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
CANALE = "https://www.youtube.com/@ArchivioFonograficoTorinese/playlists"
L, H, COL, RIGHE = 426, 240, 3, 4  # ogni foglio copertine-NN.webp ha 3x4 riquadri
CITTA = {"Turin": "Torino"}


def leggi():
    righe = (RADICE / "dati.js").read_text(encoding="utf-8").splitlines()
    return [json.loads(r.rstrip(",")) for r in righe if r.startswith("{")]


def scrivi(concerti):
    concerti = sorted(concerti, key=lambda c: c["k"])
    corpo = ",\n".join(json.dumps(c, ensure_ascii=False) for c in concerti)
    (RADICE / "dati.js").write_text(f"const CONCERTI=[\n{corpo}\n];\n", encoding="utf-8")


def youtube(url):
    r = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "-J", url],
                       capture_output=True, text=True)
    if r.returncode or not r.stdout.strip():
        sys.exit(f"YouTube non ha risposto per {url}:\n{r.stderr.strip()[-600:]}")
    return json.loads(r.stdout)


def chiave(artista):
    s = unicodedata.normalize("NFD", artista.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]", "", s).strip()


def scheda(pl):
    """Ricava i dati dal titolo e dalla descrizione. Restituisce (scheda, dubbi)."""
    dubbi = []
    titolo, descr = pl["title"].strip(), pl.get("description") or ""
    artista, sep, disco = titolo.partition(" - ")
    if not sep:
        dubbi.append("il titolo non è nella forma «Artista - Titolo»")
    luoghi = re.findall(r"live (?:at|in) ([^,\n]+), ([^(\n-]+?)\s*(?:\([A-Z]{2}\)\s*)?(?:- [^(\n]+)?\(", descr)
    date = re.findall(r"\b(\d{2})-(\d{2})-(\d{4})\b", descr)
    locale, citta = luoghi[0] if luoghi else ("", "")
    if not luoghi:
        dubbi.append("locale e città non trovati nella descrizione")
    elif len(set(luoghi)) > 1:
        dubbi.append(f"più luoghi: {luoghi}")
    if not date:
        dubbi.append("data non trovata nella descrizione")
    elif len(set(date)) > 1:
        dubbi.append("più date: la scheda mostra solo gli anni")
    citta = CITTA.get(citta.strip(), citta.strip())
    conosciuti = {(c["l"], c["c"]) for c in leggi()}
    if luoghi and (locale, citta) not in conosciuti:
        dubbi.append(f"locale nuovo per il catalogo: {locale}, {citta}")
    g, m, a = date[0] if len(set(date)) == 1 else ("", "", "")
    return {"id": pl["id"], "a": artista, "t": disco or titolo, "l": locale, "c": citta,
            "d": f"{a}-{m}-{g}" if a else "", "y": sorted({d[2] for d in date}),
            "k": chiave(artista)}, dubbi


def copertina(pl, concerti):
    """Mette la copertina nel primo riquadro libero dopo l'ultimo usato."""
    from PIL import Image
    foglio, posto = max((tuple(c["f"]) for c in concerti), default=(1, -1))
    posto += 1
    if posto == COL * RIGHE:
        foglio, posto = foglio + 1, 0
    url = max(pl["thumbnails"], key=lambda t: t.get("width") or 0)["url"]
    with urllib.request.urlopen(url, timeout=30) as r:
        img = Image.open(io.BytesIO(r.read())).convert("RGB")
    alt = round(img.width * H / L)
    if alt < img.height:  # toglie eventuali bande sopra e sotto
        y = (img.height - alt) // 2
        img = img.crop((0, y, img.width, y + alt))
    percorso = RADICE / f"copertine-{foglio:02}.webp"
    if percorso.exists():
        base = Image.open(percorso).convert("RGB")
    else:
        base = Image.new("RGB", (L * COL, H * RIGHE))
    base.paste(img.resize((L, H), Image.LANCZOS), (posto % COL * L, posto // COL * H))
    base.save(percorso, "WEBP", quality=88, method=6)
    return [foglio, posto]


def controlla(_):
    canale = {e["id"]: e["title"] for e in youtube(CANALE)["entries"]}
    if not canale:
        sys.exit("Il canale risulta senza playlist: probabile errore di lettura, non tocco nulla.")
    sito = {c["id"]: c for c in leggi()}
    print(json.dumps({
        "canale": len(canale), "sito": len(sito),
        "nuove": [{"id": i, "titolo": t} for i, t in canale.items() if i not in sito],
        "sparite": [{"id": i, "titolo": f"{c['a']} - {c['t']}"} for i, c in sito.items() if i not in canale],
        "senza_anteprima": [i for i, c in sito.items() if "p" not in c],
    }, ensure_ascii=False, indent=1))


def aggiungi(o):
    concerti = leggi()
    if any(c["id"] == o.id for c in concerti):
        sys.exit("Questa playlist è già nel catalogo.")
    pl = youtube(f"https://www.youtube.com/playlist?list={o.id}")
    if not pl.get("entries"):
        sys.exit("La playlist è vuota: la aggiungo quando avrà dei brani.")
    s, dubbi = scheda(pl)
    for campo, valore in (("a", o.artista), ("t", o.titolo), ("l", o.locale), ("c", o.citta), ("k", o.ordina)):
        if valore:
            s[campo] = valore
    if o.artista and not o.ordina:
        s["k"] = chiave(o.artista)
    if o.data:
        s["d"], s["y"] = o.data, [o.data[:4]]
    if not (s["l"] and s["y"]):
        sys.exit("Mancano dati, completali con --locale, --citta, --data: " + "; ".join(dubbi))
    s["f"] = copertina(pl, concerti)
    scrivi(concerti + [s])
    print(json.dumps({"scheda": s, "dubbi": dubbi, "brani": [e["title"] for e in pl["entries"]]},
                     ensure_ascii=False, indent=1))


def tratto_piu_intenso(audio):
    """Secondo di inizio dei 30 secondi col volume medio più alto."""
    pcm = array.array("h", subprocess.run(
        ["ffmpeg", "-v", "error", "-i", audio, "-ac", "1", "-ar", "4000", "-f", "s16le", "-"],
        capture_output=True, check=True).stdout)
    e = [sum(x * x for x in pcm[i:i + 4000]) for i in range(0, len(pcm), 4000)]
    return max(range(max(1, len(e) - 30)), key=lambda i: sum(e[i:i + 30]))


def guadagno(audio, da):
    """dB da applicare per portare il tratto a -14 LUFS, come le altre anteprime."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", str(da), "-t", "30", "-i", audio,
                        "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True, check=True)
    return -14 - float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)[-1])


def anteprima(o):
    concerti = leggi()
    c = next((c for c in concerti if c["id"] == o.id), None)
    if not c:
        sys.exit("Prima aggiungi la playlist al catalogo.")
    if o.da is None:
        o.da = tratto_piu_intenso(o.audio)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(o.da), "-t", "30", "-i", o.audio,
                    "-af", f"volume={guadagno(o.audio, o.da):.2f}dB,alimiter=limit=0.89:level=false,afade=t=in:d=0.5,afade=t=out:st=28.5:d=1.5", "-ac", "2", "-ar", "48000",
                    "-b:a", "320k", "-map_metadata", "-1", "-vn", str(RADICE / "audio" / f"{o.id}.mp3")], check=True)
    c["p"] = o.brano
    scrivi(concerti)
    print(f"Anteprima creata: {c['a']}, «{o.brano}», dal secondo {o.da:g}")


p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sp = p.add_subparsers(required=True)
sp.add_parser("controlla").set_defaults(fn=controlla)
q = sp.add_parser("aggiungi")
q.add_argument("id")
for n in ("artista", "titolo", "locale", "citta", "data", "ordina"):
    q.add_argument("--" + n)
q.set_defaults(fn=aggiungi)
q = sp.add_parser("anteprima")
q.add_argument("id")
q.add_argument("--audio", required=True)
q.add_argument("--brano", required=True)
q.add_argument("--da", type=float, help="se manca, sceglie il tratto più intenso")
q.set_defaults(fn=anteprima)
if __name__ == "__main__":
    o = p.parse_args()
    o.fn(o)
