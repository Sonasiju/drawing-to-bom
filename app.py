"""Web UI:  streamlit run app.py"""
import tempfile
from pathlib import Path

import streamlit as st

from bom import db
from bom.detect import analyse, annotate
from bom.symbols import CATALOG

st.set_page_config(page_title="Drawing to BOM", layout="wide")
st.title("Electrical drawing → BOM")
con = db.connect("bom.db")

drawing = st.text_input("Drawing name", "office-floor")
scale = st.number_input("Metres per pixel", value=0.02, format="%.4f")
upload = st.file_uploader("Drawing (PNG, JPG or one-page PDF)", type=["png", "jpg", "jpeg", "pdf"])
if upload and st.button("Process as new revision"):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ("drawing" + Path(upload.name).suffix.lower())
        path.write_bytes(upload.getvalue())
        res, gray = analyse(path)
    rid = db.save(con, drawing, upload.name, res, scale)
    Path("out").mkdir(exist_ok=True)
    annotate(gray, res, f"out/{rid}.png")

revs = db.rows(con, "SELECT id,rev FROM revisions WHERE drawing=? ORDER BY rev DESC", drawing)
if revs:
    pick = st.selectbox("Revision", revs, format_func=lambda r: f"rev {r['rev']}")
    rid = pick["id"]
    if Path(f"out/{rid}.png").exists():
        st.image(f"out/{rid}.png", caption="Green: read cleanly. Red/orange: check.")
    st.subheader("Bill of materials")
    st.dataframe(db.rows(con, "SELECT item,description,circuit,qty,unit,status FROM bom WHERE revision_id=?", rid))
    st.subheader("Needs human review")
    for r in db.rows(con, "SELECT * FROM reviews WHERE revision_id=? AND resolution IS NULL", rid):
        with st.expander(r["message"]):
            if r["component_id"] is not None:
                current = con.execute("SELECT type FROM components WHERE id=?", (r["component_id"],)).fetchone()[0]
                new_type = st.selectbox("Correct type", list(CATALOG), list(CATALOG).index(current),
                                        key=f"t{r['id']}")
                tag = st.text_input("Correct tag (optional)", key=f"g{r['id']}")
                if st.button("Apply correction", key=f"c{r['id']}"):
                    db.resolve(con, r["id"], "correct", new_type, tag.strip().upper() or None)
                    st.rerun()
                if st.button("Not a real item", key=f"x{r['id']}"):
                    db.resolve(con, r["id"], "reject")
                    st.rerun()
            if st.button("Accept as is", key=f"a{r['id']}"):
                db.resolve(con, r["id"], "accept")
                st.rerun()
    older = [r for r in revs if r["rev"] < pick["rev"]]
    if older:
        st.subheader("Changes from previous revision")
        st.dataframe([dict(change=c, item=i, detail=d) for c, i, d in db.diff(con, older[0]["id"], rid)])
