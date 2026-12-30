from collections import Counter

from bom import db
from bom.detect import analyse
from tools.make_samples import V1, V2


def read(name):
    return analyse(f"samples/{name}.png")[0]


def test_v1_counts_tags_circuits():
    res = read("office_v1")
    assert Counter(c.type for c in res.components) == Counter(v[0] for v in V1.values())
    assert {c.tag for c in res.components} == set(V1)
    assert {c.tag: c.circuit for c in res.components if c.tag != "DB1"} == {
        t: "C1" if t[0] in "SL" else "C2" for t in V1 if t != "DB1"}
    assert len(res.wires) == 7
    assert res.flags == []


def test_v2_flags_blur_and_diff(tmp_path):
    con = db.connect(tmp_path / "t.db")
    a = db.save(con, "office", "v1", read("office_v1"), 0.02)
    res = read("office_v2")
    assert {c.tag for c in res.components} == set(V2)
    assert any(f["kind"] == "blurry" and "D2" in f["message"] for f in res.flags)
    b = db.save(con, "office", "v2", res, 0.02)
    changes = {(c, i) for c, i, _ in db.diff(con, a, b)}
    assert {("added", "D3"), ("removed", "L3"), ("moved", "L2")} <= changes


def test_review_reject_updates_bom(tmp_path):
    con = db.connect(tmp_path / "t.db")
    rid = db.save(con, "office", "v2", read("office_v2"), 0.02)
    count = lambda: sum(r["qty"] for r in db.rows(con, "SELECT qty FROM bom WHERE item='downlight'"))
    before = count()
    item = db.rows(con, "SELECT id FROM reviews WHERE revision_id=? AND kind='blurry'", rid)[0]
    db.resolve(con, item["id"], "reject")
    assert count() == before - 1
