"""SQLite storage, review decisions, BOM and revision diff."""
import sqlite3
from collections import Counter

import numpy as np

from .symbols import CATALOG

SCHEMA = """
CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY, drawing TEXT, rev INTEGER, file TEXT,
  metres_per_px REAL, created TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(drawing, rev));
CREATE TABLE IF NOT EXISTS components(id INTEGER PRIMARY KEY, revision_id INTEGER, type TEXT, tag TEXT,
  circuit TEXT, x INTEGER, y INTEGER, confidence REAL, status TEXT DEFAULT 'auto');
CREATE TABLE IF NOT EXISTS wires(id INTEGER PRIMARY KEY, revision_id INTEGER, circuit TEXT,
  from_id INTEGER, to_id INTEGER, length_m REAL);
CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, revision_id INTEGER, component_id INTEGER,
  kind TEXT, message TEXT, resolution TEXT);
CREATE TABLE IF NOT EXISTS bom(revision_id INTEGER, item TEXT, description TEXT, circuit TEXT,
  qty REAL, unit TEXT, status TEXT);
"""


def connect(path="bom.db"):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def rows(con, sql, *args):
    return [dict(r) for r in con.execute(sql, args)]


def save(con, drawing, file, res, metres_per_px):
    with con:
        rev = con.execute("SELECT COALESCE(MAX(rev),0)+1 FROM revisions WHERE drawing=?",
                          (drawing,)).fetchone()[0]
        rid = con.execute("INSERT INTO revisions(drawing,rev,file,metres_per_px) VALUES(?,?,?,?)",
                          (drawing, rev, str(file), metres_per_px)).lastrowid
        ids = []
        for c in res.components:
            ids.append(con.execute(
                "INSERT INTO components(revision_id,type,tag,circuit,x,y,confidence) VALUES(?,?,?,?,?,?,?)",
                (rid, c.type, c.tag, c.circuit, *c.center, round(c.confidence, 3))).lastrowid)
        for w in res.wires:
            ends = [ids[i] for i in w.ends] + [None, None]
            con.execute("INSERT INTO wires(revision_id,circuit,from_id,to_id,length_m) VALUES(?,?,?,?,?)",
                        (rid, w.circuit, ends[0], ends[1], round(w.length_px * metres_per_px, 2)))
        for f in res.flags:
            con.execute("INSERT INTO reviews(revision_id,component_id,kind,message) VALUES(?,?,?,?)",
                        (rid, None if f["component"] is None else ids[f["component"]],
                         f["kind"], f["message"]))
        rebuild_bom(con, rid)
    return rid


def rebuild_bom(con, rid):
    con.execute("DELETE FROM bom WHERE revision_id=?", (rid,))
    pending = {r["component_id"] for r in rows(
        con, "SELECT component_id FROM reviews WHERE revision_id=? AND resolution IS NULL", rid)}
    qty, unsure = Counter(), set()
    for c in rows(con, "SELECT * FROM components WHERE revision_id=? AND status!='rejected'", rid):
        key = (c["type"], c["circuit"])
        qty[key] += 1
        if c["id"] in pending:
            unsure.add(key)
    for (kind, circuit), n in sorted(qty.items()):
        con.execute("INSERT INTO bom VALUES(?,?,?,?,?,?,?)", (
            rid, kind, CATALOG[kind][0], circuit, n, "pcs",
            "needs_review" if (kind, circuit) in unsure else "ok"))
    open_wire_issue = con.execute(
        "SELECT 1 FROM reviews WHERE revision_id=? AND resolution IS NULL "
        "AND kind IN ('circuit','dangling_wire','unwired')", (rid,)).fetchone()
    for w in rows(con, "SELECT circuit, ROUND(SUM(length_m),2) m FROM wires "
                       "WHERE revision_id=? GROUP BY circuit ORDER BY circuit", rid):
        con.execute("INSERT INTO bom VALUES(?,?,?,?,?,?,?)", (
            rid, "wire", "Wire run (plan length, no drops or slack)", w["circuit"], w["m"], "m",
            "needs_review" if open_wire_issue else "ok"))


def resolve(con, review_id, action, new_type=None, tag=None):
    """action: accept | reject | correct"""
    if action not in ("accept", "reject", "correct"):
        raise ValueError("action must be accept, reject or correct")
    if new_type and new_type not in CATALOG:
        raise ValueError(f"type must be one of {list(CATALOG)}")
    with con:
        r = con.execute("SELECT * FROM reviews WHERE id=?", (review_id,)).fetchone()
        if r is None:
            raise ValueError(f"No review item {review_id}")
        cid = r["component_id"]
        if action != "accept" and cid is None:
            raise ValueError("This item is not tied to a component; only 'accept' applies")
        if action == "reject":
            con.execute("UPDATE components SET status='rejected' WHERE id=?", (cid,))
            con.execute("UPDATE reviews SET resolution='rejected' WHERE component_id=?", (cid,))
        else:
            if action == "correct":
                con.execute("UPDATE components SET type=COALESCE(?,type), tag=COALESCE(?,tag), "
                            "status='corrected' WHERE id=?", (new_type, tag, cid))
            con.execute("UPDATE reviews SET resolution=? WHERE id=?", (action + "ed", review_id))
        rebuild_bom(con, r["revision_id"])


def _parts(con, rid):
    return rows(con, "SELECT * FROM components WHERE revision_id=? AND status!='rejected'", rid)


def diff(con, old_id, new_id):
    old, new = _parts(con, old_id), _parts(con, new_id)
    changes, pairs = [], []
    name = lambda c: c["tag"] or f"{c['type']}@({c['x']},{c['y']})"
    # Match by tag first, then by nearest position for untagged items.
    for o in list(old):
        n = next((n for n in new if o["tag"] and n["tag"] == o["tag"]), None)
        if n:
            pairs.append((o, n)); old.remove(o); new.remove(n)
    for o in list(old):
        near = [n for n in new if np.hypot(n["x"] - o["x"], n["y"] - o["y"]) < 30]
        if near:
            pairs.append((o, near[0])); old.remove(o); new.remove(near[0])
    changes += [("removed", name(o), o["type"]) for o in old]
    changes += [("added", name(n), n["type"]) for n in new]
    for o, n in pairs:
        if np.hypot(n["x"] - o["x"], n["y"] - o["y"]) > 15:
            changes.append(("moved", name(n), f"({o['x']},{o['y']}) -> ({n['x']},{n['y']})"))
        for key in ("type", "circuit", "tag"):
            if o[key] != n[key]:
                changes.append((f"{key}_changed", name(n), f"{o[key]} -> {n[key]}"))
    total = lambda rid: {(b["item"], b["circuit"]): b["qty"]
                         for b in rows(con, "SELECT * FROM bom WHERE revision_id=?", rid)}
    a, b = total(old_id), total(new_id)
    for key in sorted(a.keys() | b.keys()):
        delta = round(b.get(key, 0) - a.get(key, 0), 2)
        if abs(delta) > (0.1 if key[0] == "wire" else 0):
            changes.append(("bom_delta", f"{key[0]} {key[1]}", f"{delta:+g}"))
    return changes
