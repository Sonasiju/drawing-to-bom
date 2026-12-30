"""Draw synthetic test drawings (v1, v2) with known answers."""
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bom.symbols import SIZE, TEMPLATE_DIR, CATALOG, draw_symbol  # noqa: E402

V1 = {
    "DB1": ("panel", 100, 360),
    "S1": ("switch", 260, 180), "L1": ("light", 440, 180), "L2": ("light", 620, 180), "L3": ("light", 800, 180),
    "W1": ("switch_2way", 260, 540), "D1": ("downlight", 440, 540), "D2": ("downlight", 620, 540),
}
W1 = [("DB1", "S1"), ("S1", "L1"), ("L1", "L2"), ("L2", "L3"), ("DB1", "W1"), ("W1", "D1"), ("D1", "D2")]
# v2: one downlight added, one light removed, one light moved; D2 is smudged.
V2 = {k: v for k, v in V1.items() if k != "L3"}
V2["L2"] = ("light", 680, 180)
V2["D3"] = ("downlight", 800, 540)
W2 = [w for w in W1 if "L3" not in w] + [("D2", "D3")]


def render(parts, wires, blur=()):
    img = np.full((700, 1000), 255, np.uint8)
    for a, b in wires:
        (_, x1, y1), (_, x2, y2) = parts[a], parts[b]
        cv2.line(img, (x1, y1), (x1, y2), 0, 2)
        cv2.line(img, (x1, y2), (x2, y2), 0, 2)
    h = SIZE // 2
    for tag, (kind, x, y) in parts.items():
        img[y - h:y + h, x - h:x + h] = draw_symbol(kind)
        if tag in blur:
            img[y - h:y + h, x - h:x + h] = cv2.GaussianBlur(img[y - h:y + h, x - h:x + h], (7, 7), 2)
        cv2.putText(img, tag, (x + 18, y - 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 0, 2, cv2.LINE_AA)
    for text, y in (("C1", 250), ("C2", 480)):
        cv2.putText(img, text, (112, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 0, 2, cv2.LINE_AA)
    return img


def main(root=Path(__file__).resolve().parent.parent):
    TEMPLATE_DIR.mkdir(exist_ok=True)
    for name in CATALOG:
        cv2.imwrite(str(TEMPLATE_DIR / f"{name}.png"), draw_symbol(name))
    (root / "samples").mkdir(exist_ok=True)
    cv2.imwrite(str(root / "samples/office_v1.png"), render(V1, W1))
    cv2.imwrite(str(root / "samples/office_v2.png"), render(V2, W2, blur=("D2",)))


if __name__ == "__main__":
    main()
