#!/usr/bin/env python3
"""Build the development preview of the dashboard into a folder.

Run from a checkout of the `development` branch:

    python3 scripts/build_development.py OUT_DIR [--data-from MAIN_CHECKOUT]

--data-from copies the data files that the daily and weekly jobs update on `main` (src/data/*.json including
social_posts.json, reports.json, changes.json) from a checkout of
`main` over this checkout first, so the preview shows the same current data as the live site. Leave it out to build
with the development branch's own data (for example when testing a change to a data format).

OUT_DIR receives index.html plus the files the page fetches by relative path (reports.json, changes.json,
src/data/archive_snapshot.json, src/data/snapshot.json). The page gets a "noindex" tag and a "Development" banner
that links to the live site; neither is in src/template.html, so merging `development` into `main` doesn't carry them.
"""
import pathlib, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_FILES = ["src/data/sites_snapshot.json", "src/data/admin1.json", "src/data/archive_snapshot.json",
              "src/data/snapshot.json", "src/data/social_posts.json", "reports.json", "changes.json"]
FETCHED = ["reports.json", "changes.json", "src/data/archive_snapshot.json", "src/data/snapshot.json", "src/data/usgs_tanks.json", "src/data/social_posts.json", "src/data/places.json"]
LIVE_URL = "https://gbut.github.io/REE_Mines/"

BANNER = f"""<div id="dev-banner" style="position:fixed;left:50%;bottom:10px;transform:translateX(-50%);z-index:100000;
background:#b45309;color:#fff;font:600 12px/1.3 system-ui,sans-serif;padding:6px 12px;border-radius:6px;
box-shadow:0 2px 8px rgba(0,0,0,.35)">DEVELOPMENT version ({{commit}}) · not the live dashboard ·
<a href="{LIVE_URL}" style="color:#fff;text-decoration:underline">open live site</a>
<button onclick="this.parentNode.remove()" aria-label="Hide" style="margin-left:8px;background:none;border:0;color:#fff;cursor:pointer;font:inherit">✕</button></div>
"""

def main():
    args = sys.argv[1:]
    if not args or args[0].startswith("-"):
        sys.exit(__doc__)
    out = pathlib.Path(args[0]).resolve()
    if "--data-from" in args:
        src = pathlib.Path(args[args.index("--data-from") + 1]).resolve()
        for f in DATA_FILES:
            if (src / f).exists():
                shutil.copy2(src / f, ROOT / f)
        print(f"data files copied from {src}")

    subprocess.run([sys.executable, str(ROOT / "build.py")], check=True)
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True).stdout.strip() or "local"

    for tag, add in (("<head>", '<head>\n<meta name="robots" content="noindex">'),
                     ("<body>", "<body>\n" + BANNER.replace("{commit}", commit))):
        if html.count(tag) != 1:
            sys.exit(f"build_development.py: expected exactly one {tag} in index.html")
        html = html.replace(tag, add)
    html = html.replace("<title>", "<title>[Development] ", 1)

    if out.exists():
        shutil.rmtree(out)
    (out / "src/data").mkdir(parents=True)
    (out / "index.html").write_text(html, encoding="utf-8")
    for f in FETCHED:
        if (ROOT / f).exists():
            shutil.copy2(ROOT / f, out / f)
    print(f"wrote development preview to {out} (commit {commit})")

if __name__ == "__main__":
    main()
