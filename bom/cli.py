import argparse
import csv
from pathlib import Path

from . import db
from .detect import analyse, annotate


def show(records):
    if not records:
        print("(none)")
        return
    keys = list(records[0])
    width = {k: max(len(k), *(len(str(r[k])) for r in records)) for k in keys}
    print("  ".join(k.ljust(width[k]) for k in keys))
    for r in records:
        print("  ".join(str(r[k]).ljust(width[k]) for k in keys))


def revision_id(con, drawing, rev):
    row = con.execute("SELECT id FROM revisions WHERE drawing=?1 AND (?2 IS NULL OR rev=?2) "
                      "ORDER BY rev DESC", (drawing, rev)).fetchone()
    if not row:
        raise SystemExit(f"No such drawing/revision: {drawing} {rev or ''}")
    return row[0]


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m bom.cli")
    p.add_argument("--db", default="bom.db")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("process"); a.add_argument("file"); a.add_argument("--drawing", required=True)
    a.add_argument("--metres-per-px", type=float, default=0.02); a.add_argument("--out", default="out")
    for cmd in ("bom", "review"):
        a = sub.add_parser(cmd); a.add_argument("drawing"); a.add_argument("--rev", type=int)
        if cmd == "bom":
            a.add_argument("--csv")
    a = sub.add_parser("resolve"); a.add_argument("review_id", type=int)
    a.add_argument("action", choices=["accept", "reject", "correct"])
    a.add_argument("--type"); a.add_argument("--tag")
    a = sub.add_parser("diff"); a.add_argument("drawing"); a.add_argument("old", type=int); a.add_argument("new", type=int)
    args = p.parse_args(argv)
    con = db.connect(args.db)

    if args.cmd == "process":
        res, gray = analyse(args.file)
        rid = db.save(con, args.drawing, args.file, res, args.metres_per_px)
        Path(args.out).mkdir(exist_ok=True)
        rev = con.execute("SELECT rev FROM revisions WHERE id=?", (rid,)).fetchone()[0]
        overlay = Path(args.out) / f"{Path(args.drawing).name}_rev{rev}.png"
        annotate(gray, res, overlay)
        print(f"{args.drawing} rev {rev}: {len(res.components)} devices, {len(res.wires)} wire runs, "
              f"{len(res.flags)} review flags. Overlay: {overlay}")
    elif args.cmd == "bom":
        data = db.rows(con, "SELECT item,description,circuit,qty,unit,status FROM bom WHERE revision_id=?",
                       revision_id(con, args.drawing, args.rev))
        show(data)
        if args.csv and data:
            with open(args.csv, "w", newline="") as f:
                w = csv.DictWriter(f, data[0]); w.writeheader(); w.writerows(data)
    elif args.cmd == "review":
        show(db.rows(con, "SELECT id,kind,message FROM reviews WHERE revision_id=? AND resolution IS NULL",
                     revision_id(con, args.drawing, args.rev)))
    elif args.cmd == "resolve":
        db.resolve(con, args.review_id, args.action, args.type, args.tag)
        print("Saved; BOM rebuilt.")
    else:
        changes = db.diff(con, revision_id(con, args.drawing, args.old), revision_id(con, args.drawing, args.new))
        show([dict(change=c, item=i, detail=d) for c, i, d in changes])


if __name__ == "__main__":
    main()
