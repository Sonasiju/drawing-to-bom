"""Symbol legend. Replace templates/*.png with crops from your client's legend."""
from pathlib import Path
import cv2
import numpy as np

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"

# name -> (description, tag prefix)
CATALOG = {
    "light": ("Ceiling light", "L"),
    "downlight": ("Recessed downlight", "D"),
    "switch": ("One-way switch", "S"),
    "switch_2way": ("Two-way switch", "W"),
    "panel": ("Distribution board", "DB"),
}
SIZE = 44


def draw_symbol(name):
    img = np.full((SIZE, SIZE), 255, np.uint8)
    c, r, aa = SIZE // 2, 18, cv2.LINE_AA
    if name == "light":
        cv2.circle(img, (c, c), r, 0, 2, aa)
        d = int(r * 0.7)
        cv2.line(img, (c - d, c - d), (c + d, c + d), 0, 2, aa)
        cv2.line(img, (c - d, c + d), (c + d, c - d), 0, 2, aa)
    elif name == "downlight":
        cv2.circle(img, (c, c), r, 0, 2, aa)
        cv2.circle(img, (c, c), 8, 0, -1, aa)
    elif name in ("switch", "switch_2way"):
        cv2.circle(img, (c, c), r, 0, 2, aa)
        text = "S" if name == "switch" else "S2"
        (w, h), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.65, 2)
        cv2.putText(img, text, (c - w // 2, c + h // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.65, 0, 2, aa)
    elif name == "panel":
        cv2.rectangle(img, (3, 9), (SIZE - 4, SIZE - 10), 0, 2)
        cv2.fillPoly(img, [np.array([(3, SIZE - 10), (SIZE - 4, 9), (SIZE - 4, SIZE - 10)])], 0)
    return img


def load_templates():
    out = {}
    for name in CATALOG:
        path = TEMPLATE_DIR / f"{name}.png"
        img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE) if path.exists() else None
        out[name] = img if img is not None else draw_symbol(name)
    return out
