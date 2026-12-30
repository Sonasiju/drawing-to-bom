# Drawing to BOM

Reads an electrical/lighting drawing, stores devices, circuits and wire runs in SQLite,
flags doubtful reads for a human, and reports changes between revisions.

## Setup
Install Tesseract OCR (`apt install tesseract-ocr`, `brew install tesseract`, or the Windows installer), then:

    pip install -r requirements.txt
    python -m pytest -q

## Demo
    python -m bom.cli process samples/office_v1.png --drawing office
    python -m bom.cli process samples/office_v2.png --drawing office
    python -m bom.cli bom office --csv bom.csv
    python -m bom.cli review office
    python -m bom.cli resolve <id> accept          # or: reject / correct --type light --tag L4
    python -m bom.cli diff office 1 2
    streamlit run app.py                           # web UI

## How it works
| Step | Method |
|---|---|
| Symbols | OpenCV template matching against `templates/` |
| Tags and circuit labels | Tesseract OCR |
| Wire runs | Horizontal/vertical line extraction |
| Circuits | Runs sharing a device are grouped; the panel separates them |
| Double-check | Symbol type against tag prefix, orphan tags, duplicates, numbering gaps |
| Review flags | Weak match, blur/fade, missing tag, unwired device, loose wire, unclear circuit |
| Revisions | Match by tag, then position; report added, removed, moved, changed and BOM deltas |

## Current limits
- Tested only on the synthetic drawings in `samples/`. Real drawings need templates cropped
  from their legend, and thresholds in `bom/detect.py` retuned.
- Templates are matched upright only; rotated symbols need their own templates.
- Wires must be horizontal or vertical. Crossings without a hop are read as joined.
- One sheet per file. PDFs are rendered to images; DWG/DXF is not supported.
- Wire length is plan length only (set `--metres-per-px`), without vertical drops or slack.
- Tag prefixes: L light, D downlight, S switch, W two-way switch, DB panel; circuits C1, C2...
