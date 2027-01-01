"""Makes the pages in version-*/html from the drawings in version-*/editable.

Run it after a drawing changes: python3 design/concepts/make_html.py
"""

import json
import re
from html import escape
from pathlib import Path

HERE = Path(__file__).parent
NOTE = "Concept only, for possible later use. Not the chosen design and not part of the product."


def read(path):
    source = path.read_text()
    inner = re.search(r"<x-dc>(.*?)</x-dc>", source, re.S)[1]
    helmet = re.search(r"<helmet>(.*?)</helmet>", inner, re.S)[1]
    return {
        "lang": re.search(r'<html lang="([^"]+)"', source)[1],
        "title": re.search(r"<title>(.*?)</title>", source)[1],
        "scripts": re.findall(r'<script src="\./(3d/[^"]+)"', source),
        "links": re.findall(r"<link[^>]+>", helmet),
        "styles": re.findall(r"<style>.*?</style>", helmet, re.S),
        "drawing": re.sub(r"<helmet>.*?</helmet>", "", inner, flags=re.S).strip(),
        "logic": re.search(r'<script type="text/x-dc"[^>]*>(.*?)</script>', source, re.S)[1].strip(),
    }


def needed(name, parts, found):
    """The page and every page that is drawn inside it."""
    if name not in found:
        found.append(name)
        for other in re.findall(r'<dc-import name="(\w+)"', parts[name]["drawing"]):
            needed(other, parts, found)
    return found


def links(text):
    return text.replace(".dc.html", ".html")


def page(name, parts):
    names = needed(name, parts, [])
    first = parts[name]
    every = lambda key: dict.fromkeys(x for n in names for x in parts[n][key])
    narrow = "<style>#page{max-width:390px;margin:0 auto;overflow-x:clip}</style>" if name.startswith("Phone") else ""
    bodies = "\n".join(
        f'<template data-page="{n}">\n{links(parts[n]["drawing"])}\n</template>\n'
        f'<script type="text/plain" data-for="{n}">\n{links(parts[n]["logic"])}\n</script>'
        for n in names
    )
    lines = [
        "<!doctype html>",
        f"<!-- {NOTE} Made by make_html.py from ../editable/{name}.dc.html -->",
        f'<html lang="{first["lang"]}">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f'<title>{first["title"]}</title>',
        *every("links"),
        *every("styles"),
        narrow,
        "</head>",
        "<body>",
        f'<div id="page" data-start="{name}"></div>',
        bodies,
        '<script src="../../viewer.js"></script>',
        *(f'<script src="../editable/{s}"></script>' for s in every("scripts")),
        "</body>",
        "</html>",
    ]
    return "\n".join(x for x in lines if x) + "\n"


def index(number, canvas):
    groups = ""
    for group in canvas["pages"]:
        items = "".join(
            f'<li><a href="{links(f)}">{escape(re.sub(r"^[0-9]+[.] ", "", canvas["boards"][f].get("title", f)))}</a></li>'
            for f in canvas["order"]
            if canvas["boards"][f].get("page", canvas["pages"][0]["id"]) == group["id"]
        )
        groups += f'<section><h2>{escape(group["name"])}</h2><ul>{items}</ul></section>\n'
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Design concept, version {number}</title>
<style>
body{{margin:0 auto;max-width:1100px;padding:32px 20px 60px;font:16px/1.6 system-ui,sans-serif;color:#17191C}}
h1{{margin:0;font-size:32px;line-height:1.2}}h2{{margin:0 0 6px;font-size:17px}}p{{max-width:640px}}
main{{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:28px;padding-top:16px}}
ul{{margin:0;padding:0;list-style:none}}a{{display:block;padding:5px 0;color:#1F4FBF}}
</style>
</head>
<body>
<h1>Design concept, version {number}</h1>
<p>{NOTE} All names and figures are made up.</p>
<main>
{groups}</main>
</body>
</html>
"""


for folder in sorted(HERE.glob("version-*")):
    parts = {f.name[: -len(".dc.html")]: read(f) for f in (folder / "editable").glob("*.dc.html")}
    out = folder / "html"
    out.mkdir(exist_ok=True)
    for old in out.glob("*.html"):
        old.unlink()
    for name in parts:
        (out / f"{name}.html").write_text(page(name, parts))
    canvas = json.loads((folder / "editable" / "canvas.json").read_text())
    (out / "index.html").write_text(index(folder.name[-1], canvas))
    print(folder.name, len(parts), "pages")
