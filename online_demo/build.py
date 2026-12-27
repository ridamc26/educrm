"""Builds the online demo: a folder of plain files that any web host can serve.

    python -m online_demo.build --python FOLDER --out FOLDER [--media FOLDER]

The first folder holds the files of Pyodide, which is Python for browsers. The last holds the
slides and the video, from the `media` branch. The workflow in `.github/workflows/online-demo.yml`
fetches both, builds and publishes.
"""
from __future__ import annotations

import argparse
import html
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = Path(__file__).resolve().parent / "page"
RULES = "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; media-src 'self'; base-uri 'none'; form-action 'none'"

# The screens are written for a server where every address starts at "/". Here they live in a folder.
ONCE = {
    "office/js/app.js": [('history.replaceState(null, "", "/")', 'history.replaceState(null, "", location.pathname)', 1), ('location.assign("/")', "location.assign(location.pathname)", 4)],
    "student/open.js": [('location.pathname.split("/").pop()', 'new URLSearchParams(location.search).get("link")', 1)],
}
FILES = re.compile(r"""(["'(])/((?:js/|fonts/)?[a-z-]+\.(?:js|css|svg|woff2))(?=["')])""")
REQUESTS = re.compile(r"""["'`]/(?:api|open|phone)/""")
ADDRESS = re.compile(r"""["'`(]/[a-z][^"'`)]*""")


def screens(source: str, out: Path) -> None:
    """Copy one door's screens, and make every address in them start from its own file."""
    for folder in (ROOT / "web" / source, ROOT / "web" / "shared"):
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            name = path.relative_to(folder).as_posix()
            to = out / name
            to.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix not in (".js", ".css", ".html"):
                shutil.copyfile(path, to)
                continue
            up = "../" * name.count("/")
            text = FILES.sub(lambda m: f"{m[1]}{up or './'}{m[2]}", path.read_text(encoding="utf-8"))
            for old, new, times in ONCE.get(f"{out.name}/{name}", []):
                if text.count(old) != times:
                    raise SystemExit(f"{name} has changed: expected {times} of {old}")
                text = text.replace(old, new)
            if path.suffix == ".html":
                rules = RULES + ("; require-trusted-types-for 'script'; trusted-types 'none'" if source == "office" else "")
                text = text.replace("<title>", f'<meta http-equiv="Content-Security-Policy" content="{rules}">\n<script src="../frame.js"></script>\n<title>', 1)
            left = [a for a in ADDRESS.findall(REQUESTS.sub("", text)) if path.suffix != ".js" or "." in a]
            if left:
                raise SystemExit(f"{name} still points at the top of the site: {left[:3]}")
            to.write_text(text, encoding="utf-8")


def papers(media: Path, out: Path) -> None:
    """The slides and the video, each on a page that opens without an account."""
    frame = (PAGE / "paper.html").read_text(encoding="utf-8")
    said = [line for line in (media / "slides.txt").read_text(encoding="utf-8").splitlines() if line]
    pictures = [f"slide-{i:02d}.jpg" for i in range(1, len(said) + 1)]
    rows = "\n".join(f'<li><img src="{picture}" width="1920" height="1080" alt="{html.escape(words)}"></li>' for picture, words in zip(pictures, said))
    pages = {
        "slides": ("Slides", f"""<div class="top"><h1>EduCRM in {len(said)} slides</h1><p><a href="EduCRM-slides.pptx" download>Download the PowerPoint</a></p><p><a href="EduCRM-slides.pdf">Open as a PDF</a></p></div>
<ol>
{rows}
</ol>""", ["EduCRM-slides.pptx", "EduCRM-slides.pdf", *pictures]),
        "video": ("Video", """<div class="top"><h1>EduCRM in two and a half minutes</h1><p>The words are shown on the picture too.</p></div>
<video controls preload="metadata" poster="poster.jpg" src="EduCRM-demo.mp4" width="1920" height="1080"></video>""", ["EduCRM-demo.mp4", "poster.jpg"]),
    }
    for name, (title, body, files) in pages.items():
        (out / name).mkdir()
        (out / name / "index.html").write_text(frame.replace("TITLE", title).replace("BODY", body), encoding="utf-8")
        for file in files:
            shutil.copyfile(media / file, out / name / file)
    shutil.copyfile(PAGE / "paper.css", out / "paper.css")


def build(out: Path, python: Path | None = None, media: Path | None = None) -> None:
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    screens("office", out / "office")
    screens("public", out / "student")
    for name in ("page.css", "page.js", "frame.js", "relay.js", "phones.js", "qr.js"):
        shutil.copyfile(PAGE / name, out / name)
    relays = " ".join(dict.fromkeys(re.findall(r"wss://[\w.:-]+", (PAGE / "relay.js").read_text(encoding="utf-8"))))
    shutil.copytree(PAGE / "join", out / "join")
    (out / "join" / "index.html").write_text((PAGE / "join" / "index.html").read_text(encoding="utf-8").replace("RELAYS", relays), encoding="utf-8")
    more = '<a href="slides/" target="_blank">Slides</a><a href="video/" target="_blank">Video</a>' if media else ""
    (out / "index.html").write_text((PAGE / "index.html").read_text(encoding="utf-8").replace("MEDIA", more).replace("RELAYS", relays), encoding="utf-8")
    if media:
        papers(media, out)
    with zipfile.ZipFile(out / "educrm.zip", "w", zipfile.ZIP_DEFLATED) as program:
        for path in [*sorted((ROOT / "educrm").rglob("*.py")), *sorted((ROOT / "online_demo").glob("*.py")), *sorted((ROOT / "web").rglob("*"))]:
            if path.is_file() and path.suffix != ".woff2":  # the page serves its own fonts
                program.write(path, path.relative_to(ROOT).as_posix())
    if python:
        shutil.copytree(python, out / "pyodide")
    size = sum(p.stat().st_size for p in [out / "educrm.zip", *(out / "pyodide").glob("*")] if p.suffix in (".zip", ".whl", ".wasm", ".json"))
    worker = (PAGE / "worker.js").read_text(encoding="utf-8")
    (out / "worker.js").write_text(worker.replace("const TOTAL = 1;", f"const TOTAL = {size};"), encoding="utf-8")
    print(f"Built {out}: {sum(p.stat().st_size for p in out.rglob('*') if p.is_file()) / 1e6:.1f} MB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--media", type=Path)
    choice = parser.parse_args()
    if not (choice.python / "pyodide.mjs").exists():
        sys.exit(f"There is no pyodide.mjs in {choice.python}")
    build(choice.out, choice.python, choice.media)
