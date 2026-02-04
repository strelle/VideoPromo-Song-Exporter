# VideoPromo Song Exporter

GUI-App (Python + Tkinter) zum Abgleichen von Playbacks mit einem Probe-Video. Findet Songs anhand der Audio-Spur und erzeugt H.264 Clips mit optionalem Vor-/Nachlauf.

## Voraussetzungen
- `ffmpeg` im PATH (Homebrew: `brew install ffmpeg`)
- Python 3.10+
- Tkinter muss verfuegbar sein (bei Homebrew-Python: `brew install python-tk@3.12`)

## Installation
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Start
GUI:
```bash
./run_app.command
```

CLI (falls Tkinter fehlt):
```bash
./run_cli.command
```

## Hinweise
- Fuer jede Playback-Datei wird ein Match gesucht. Treffer unter 50% Coverage werden automatisch uebersprungen.
- Clips unter 90 Sekunden werden automatisch uebersprungen.
- Zusaetzliche Filter: Kombinierte Merkmale (Chroma+MFCC+Onset) mit Peak-Prominence verhindern Fehl-Treffer bei nicht vorhandenen Songs.
- Vor dem Export wird eine Match-Vorschau mit Liste und Mini-Timeline angezeigt.
- Audio wird beim Export linear auf -16 LUFS normalisiert (kein Dynamik-Compression).

## Nachbearbeitung bereits exportierter Clips
```bash
./normalize_clips.py --input "/Users/strelle/Desktop/Proben Extractor/Final Clips" --output "/Users/strelle/Desktop/Proben Extractor/Final Clips Normalized"
```
