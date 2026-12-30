"""Read a drawing: symbols, tags, wire runs, circuits, and review flags."""
import re
from dataclasses import dataclass, field

import cv2
import numpy as np
import pytesseract

from .symbols import CATALOG, load_templates

ACCEPT, CANDIDATE = 0.82, 0.55
TAG_RE = re.compile(r"^(DB|L|D|S|W)(\d{1,3})$")
CIRCUIT_RE = re.compile(r"^C(\d{1,2})$")


@dataclass
class Component:
    type: str
    x: int
    y: int
    w: int
    h: int
    confidence: float
    tag: str = ""
    circuit: str = ""

    @property
    def center(self):
        return (self.x + self.w // 2, self.y + self.h // 2)


@dataclass
class WireRun:
    ends: list          # indexes into components
    length_px: float
    box: tuple
    circuit: str = ""


@dataclass
class Result:
    components: list = field(default_factory=list)
    wires: list = field(default_factory=list)
    flags: list = field(default_factory=list)   # dicts: kind, message, component, box

    def flag(self, kind, message, component=None, box=None):
        self.flags.append(dict(kind=kind, message=message, component=component, box=box))


def load_image(path):
    if str(path).lower().endswith(".pdf"):
        import pymupdf
        with pymupdf.open(path) as doc:
            if len(doc) > 1:
                raise ValueError("Multi-page PDF: split it and process one sheet at a time")
            pix = doc[0].get_pixmap(dpi=144, colorspace=pymupdf.csGRAY)
            return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).copy()
    img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError(f"Cannot read drawing: {path}")
    return img


def find_symbols(gray):
    hits = []
    for name, tpl in load_templates().items():
        for scale in (0.92, 1.0, 1.08):
            t = cv2.resize(tpl, None, fx=scale, fy=scale)
            if t.shape[0] > gray.shape[0] or t.shape[1] > gray.shape[1]:
                continue
            score = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)
            peaks = (score >= CANDIDATE) & (score == cv2.dilate(score, np.ones((9, 9))))
            for y, x in zip(*np.where(peaks)):
                hits.append(Component(name, int(x), int(y), t.shape[1], t.shape[0], float(score[y, x])))
    kept = []
    for h in sorted(hits, key=lambda c: -c.confidence):
        if all(np.hypot(h.center[0] - k.center[0], h.center[1] - k.center[1]) > 30 for k in kept):
            kept.append(h)
    return sorted(kept, key=lambda c: (c.center[1] // 40, c.center[0]))


def line_mask(gray, components):
    """Horizontal and vertical wires, with symbols erased."""
    ink = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY_INV)[1]
    for c in components:
        ink[max(c.y, 0):c.y + c.h, max(c.x, 0):c.x + c.w] = 0
    horiz = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, 31), np.uint8))
    vert = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((31, 1), np.uint8))
    return horiz, vert


def read_labels(gray, components, wires_mask):
    """OCR every tag and circuit label, after removing symbols and wires."""
    clean = gray.copy()
    clean[cv2.dilate(wires_mask, np.ones((3, 3))) > 0] = 255
    for c in components:
        clean[max(c.y, 0):c.y + c.h, max(c.x, 0):c.x + c.w] = 255
    # OCR one word-sized blob at a time: far more reliable than whole-page OCR.
    ink = cv2.threshold(clean, 160, 255, cv2.THRESH_BINARY_INV)[1]
    blobs = cv2.dilate(ink, np.ones((3, 7), np.uint8))
    contours = cv2.findContours(blobs, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    labels = []
    for x, y, w, h in map(cv2.boundingRect, contours):
        if not (10 <= h <= 45 and 12 <= w <= 110):
            continue
        crop = cv2.copyMakeBorder(clean[y:y + h, x:x + w], 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=255)
        crop = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        text = pytesseract.image_to_string(
            crop, config="--psm 7 -c tessedit_char_whitelist=CDBLSW0123456789").strip().upper()
        if TAG_RE.match(text) or CIRCUIT_RE.match(text):
            labels.append((text, x + w / 2, y + h / 2))
    return labels


def assign_tags(res, labels):
    tags = [l for l in labels if TAG_RE.match(l[0])]
    pairs = sorted(
        (np.hypot(c.center[0] - x, c.center[1] - y), ci, li)
        for ci, c in enumerate(res.components)
        for li, (_, x, y) in enumerate(tags))
    used_c, used_l = set(), set()
    for dist, ci, li in pairs:
        if dist <= 65 and ci not in used_c and li not in used_l:
            res.components[ci].tag = tags[li][0]
            used_c.add(ci)
            used_l.add(li)
    for li, (text, x, y) in enumerate(tags):
        if li not in used_l:
            res.flag("orphan_tag", f"Tag {text} has no detected symbol (possible missed item)",
                     box=(int(x) - 30, int(y) - 30, 60, 60))


def trace_wires(res, horiz, vert):
    count, lab = cv2.connectedComponents(cv2.bitwise_or(horiz, vert))
    for i in range(1, count):
        mask = lab == i
        length = 0
        for part in (horiz, vert):
            n, _, stats, _ = cv2.connectedComponentsWithStats(part * mask.astype(np.uint8))
            for s in stats[1:n]:
                length += max(s[cv2.CC_STAT_WIDTH], s[cv2.CC_STAT_HEIGHT])
        ys, xs = np.where(mask)
        ends, gap = [], 0
        for ci, c in enumerate(res.components):
            m = 8
            if ((xs >= c.x - m) & (xs <= c.x + c.w + m) & (ys >= c.y - m) & (ys <= c.y + c.h + m)).any():
                ends.append(ci)
                gap += c.w / 2      # wire runs on to the symbol's centre
        box = (int(xs.min()), int(ys.min()), int(np.ptp(xs)) + 1, int(np.ptp(ys)) + 1)
        res.wires.append(WireRun(ends, float(length + gap), box))


def group_circuits(res, labels):
    parent = list(range(len(res.wires)))

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i

    # Runs sharing a device belong to one circuit; the panel separates circuits.
    for ci, c in enumerate(res.components):
        if c.type == "panel":
            continue
        shared = [i for i, w in enumerate(res.wires) if ci in w.ends]
        for i in shared[1:]:
            parent[root(i)] = root(shared[0])

    names = {}
    for text, x, y in labels:
        if CIRCUIT_RE.match(text) and res.wires:
            def gap(w):
                bx, by, bw, bh = w.box
                return np.hypot(max(bx - x, 0, x - bx - bw), max(by - y, 0, y - by - bh))
            i = min(range(len(res.wires)), key=lambda k: gap(res.wires[k]))
            if gap(res.wires[i]) <= 40:
                names.setdefault(root(i), set()).add(text)

    for r in sorted({root(i) for i in range(len(res.wires))}):
        found = sorted(names.get(r, []))
        members = [i for i in range(len(res.wires)) if root(i) == r]
        if len(found) != 1:
            why = "no circuit label" if not found else f"conflicting labels {found}"
            res.flag("circuit", f"Wire group has {why}", box=res.wires[members[0]].box)
        for i in members:
            res.wires[i].circuit = found[0] if len(found) == 1 else "UNASSIGNED"
            for ci in res.wires[i].ends:
                if res.components[ci].type != "panel":
                    res.components[ci].circuit = res.wires[i].circuit


def sharpness(gray, c):
    """Share of dark-ish pixels that are properly black: drops when blurred or faded."""
    crop = gray[max(c.y, 0):c.y + c.h, max(c.x, 0):c.x + c.w]
    ink = crop < 220
    return float((crop < 90).sum()) / max(int(ink.sum()), 1)


def validate(res, gray):
    typical = float(np.median([sharpness(gray, c) for c in res.components])) if res.components else 0
    seen = {}
    for i, c in enumerate(res.components):
        label = c.tag or f"{c.type} at {c.center}"
        box = (c.x, c.y, c.w, c.h)
        if c.confidence < ACCEPT:
            res.flag("low_confidence", f"{label}: symbol match only {c.confidence:.2f}", i, box)
        if typical and sharpness(gray, c) < 0.7 * typical:
            res.flag("blurry", f"{label}: looks blurry or faded", i, box)
        if not c.tag:
            res.flag("missing_tag", f"{label}: no readable tag", i, box)
        else:
            if TAG_RE.match(c.tag).group(1) != CATALOG[c.type][1]:
                res.flag("tag_mismatch", f"{c.tag} is drawn as a {c.type}", i, box)
            if c.tag in seen:
                res.flag("duplicate_tag", f"Tag {c.tag} appears more than once", i, box)
            seen[c.tag] = i
        if not any(i in w.ends for w in res.wires):
            res.flag("unwired", f"{label}: no wire connected", i, box)
    for w in res.wires:
        if len(w.ends) < 2:
            res.flag("dangling_wire", "Wire run has a loose end", box=w.box)

    # Count check: symbol detection and tag text are two independent readings.
    for prefix in {v[1] for v in CATALOG.values()}:
        nums = sorted(int(m.group(2)) for t in seen if (m := TAG_RE.match(t)) and m.group(1) == prefix)
        gaps = sorted(set(range(1, max(nums, default=0) + 1)) - set(nums))
        if gaps:
            res.flag("count_check", f"Gap in {prefix} numbering: {[prefix + str(n) for n in gaps]}")


def analyse(path):
    gray = load_image(path)
    res = Result(components=find_symbols(gray))
    horiz, vert = line_mask(gray, res.components)
    labels = read_labels(gray, res.components, cv2.bitwise_or(horiz, vert))
    assign_tags(res, labels)
    trace_wires(res, horiz, vert)
    group_circuits(res, labels)
    validate(res, gray)
    if not res.components:
        res.flag("empty", "No symbols recognised: check the templates match this drawing's legend")
    return res, gray


def annotate(gray, res, path):
    out = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    flagged = {f["component"] for f in res.flags if f["component"] is not None}
    for i, c in enumerate(res.components):
        colour = (0, 0, 230) if i in flagged else (0, 160, 0)
        cv2.rectangle(out, (c.x - 2, c.y - 2), (c.x + c.w + 2, c.y + c.h + 2), colour, 2)
    for f in res.flags:
        if f["component"] is None and f["box"]:
            x, y, w, h = f["box"]
            cv2.rectangle(out, (x - 4, y - 4), (x + w + 4, y + h + 4), (0, 140, 255), 2)
    cv2.imwrite(str(path), out)
