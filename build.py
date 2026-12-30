#!/usr/bin/env python3
"""Build index.html from src/template.html and the saved data copies.

Usage:  python3 build.py           # writes index.html
        python3 build.py --release # also sets the dashboard version to today; only when promoting development to live
        python3 build.py --check   # exits 1 if index.html is out of date

Inputs (all relative to the repository root):
  src/template.html               page markup, styles and script, with placeholders
  src/version.txt                 the dashboard version (YYMMDD), changed only by --release
  src/data/sites_snapshot.json    saved copy of the Stimson + Myanmar Witness sites and the Myanmar outline
  src/data/archive_snapshot.json  saved copy of the manually collected archive (Articles and Reports section)
  src/data/snapshot.json          the date the saved copies were taken
  reports.json                    the Reports list (also fetched live by the page)
  changes.json                    the Stimson change log written by scripts/refresh_data.py (also fetched live)

The saved copies are only fallbacks: the page loads every source live when it opens.
"""
import datetime, json, pathlib, re, sys
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parent
SRC = ROOT / "src"

def read(p): return (ROOT / p).read_text(encoding="utf-8")

def embed(text):
    # Validate the JSON, then make it safe to place inside a <script> element.
    json.loads(text)
    return text.strip().replace("</", "<\\/")

def today():
    # Today as YYMMDD, in the owner's time zone.
    return datetime.datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%y%m%d")

def version():
    # "Dashboard version" in the header: the date the dashboard itself last changed, not its content.
    v = read("src/version.txt").strip()
    if not re.fullmatch(r"\d{6}", v):
        sys.exit(f"build.py: src/version.txt should hold a YYMMDD date, found {v!r}")
    return v

def build():
    t = read("src/template.html")
    snap = json.loads(read("src/data/snapshot.json"))
    parts = {
        "/*DATA*/null": embed(read("src/data/sites_snapshot.json")),
        "/*ARCHIVE*/null": embed(read("src/data/archive_snapshot.json")),
        "/*REPORTS*/null": embed(read("reports.json")),
        "/*CHANGES*/null": embed(read("changes.json")),
        "{{VERSION}}": version(),
        "{{SNAPSHOT_DATE}}": snap["short"],
        "{{SNAPSHOT_UPDATED}}": snap.get("updated", ""),
    }
    for k, v in parts.items():
        if t.count(k) != 1:
            sys.exit(f"build.py: expected exactly one {k!r} in src/template.html, found {t.count(k)}")
        t = t.replace(k, v)
    return t

if __name__ == "__main__":
    target = ROOT / "index.html"
    if "--check" in sys.argv:
        same = target.exists() and target.read_text(encoding="utf-8") == build()
        print("index.html is up to date" if same else "index.html is OUT OF DATE: run python3 build.py")
        sys.exit(0 if same else 1)
    if "--release" in sys.argv:
        (SRC / "version.txt").write_text(today() + "\n", encoding="utf-8")
    out = build()
    target.write_text(out, encoding="utf-8")
    print(f"wrote index.html ({len(out):,} bytes)")
