"""Generate bilingual standalone AWS SVG downloads from their plate definitions."""
import argparse
from base64 import b64encode
import json
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
NS = "http://www.w3.org/2000/svg"
POSITIONS = {
    "flow": (48, 204, 207), "worker": (339, 204, 207),
    "runtime": (630, 204, 207), "bedrock": (921, 204, 207),
    "graph": (1209, 124, 243), "anthropic": (1209, 309, 243),
    "artifacts": (48, 449, 326), "secrets": (424, 449, 326), "logs": (800, 449, 328),
}
PALETTE = {
    "flow": "#a82673", "worker": "#b34e10", "runtime": "#087288", "bedrock": "#087288",
    "graph": "#4563a2", "anthropic": "#8f603d", "artifacts": "#417038",
    "secrets": "#ab3a4b", "logs": "#834b97",
}


def add(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {key.replace("_", "-"): str(value) for key, value in attrs.items()})


def text(parent, x, y, value, size=17, weight=400, color="#26374c", **attrs):
    add(parent, "text", x=x, y=y, font_size=size, font_weight=weight, fill=color, **attrs).text = value


def wire(svg, start, end, path, caption, x, y, optional=False):
    style = {"stroke_dasharray": "6 5"} if optional else {}
    add(svg, "path", d=path, fill="none", stroke="#54647b", stroke_width=2, data_from=start, data_to=end,
        marker_end="url(#aws-arrow)", **style)
    text(svg, x, y, caption, 13, 600, text_anchor="middle")


def component(svg, node):
    ident = node["id"]
    x, y, width = POSITIONS[ident]
    group = add(svg, "g", **{"class": "node", "data_node": ident}, transform=f"translate({x} {y})",
                aria_label=node["name"] + " · " + node["status"])
    add(group, "title").text = node["name"] + " · " + node["detail"]
    add(group, "rect", **{"class": "box"}, width=width, height=94, rx=8, fill="#ffffff", stroke="#a9b5c3")
    add(group, "rect", x=1, y=12, width=4, height=70, rx=2, fill=PALETTE[ident])
    if ident not in {"graph", "anthropic"}:
        icon = (ROOT / "aws-icons" / f"{ident}.svg").read_bytes()
        uri = "data:image/svg+xml;base64," + b64encode(icon).decode("ascii")
        add(group, "image", x=16, y=-18, width=29, height=29, href=uri)
    text(group, 16, 33, node["name"], 17, 700, "#18283c")
    text(group, 16, 53, node["line1"], 13, 500)
    text(group, 16, 74, node["line2"], 13, 400, "#47596d")


def render(data, lang):
    c = data["captions"]
    svg = ET.Element("svg", {"xmlns": NS, "width": "1480", "height": "612", "viewBox": "0 0 1480 612",
                             "role": "img", "aria-labelledby": "aws-title aws-desc", "lang": lang,
                             "font-family": "Arial, Helvetica, sans-serif"})
    add(svg, "title", id="aws-title").text = data["title"]
    add(svg, "desc", id="aws-desc").text = data["summary"]
    defs = add(svg, "defs")
    marker = add(defs, "marker", id="aws-arrow", markerWidth=7, markerHeight=7,
                 refX=6, refY=3.5, orient="auto")
    add(marker, "path", d="M0 0 7 3.5 0 7Z", fill="#54647b")
    add(svg, "rect", width=1480, height=612, fill="#ffffff")
    add(svg, "rect", width=1480, height=84, fill="#17283c")
    text(svg, 30, 25, c["eyebrow"], 11, 700, "#cadefa", letter_spacing=1.5)
    text(svg, 30, 60, data["title"], 31, 700, "#ffffff")
    add(svg, "rect", x=19, y=104, width=1138, height=459, rx=12, fill="#f3f6fa", stroke="#8392a5")
    text(svg, 48, 135, c["region"], 20, 700)
    text(svg, 1209, 109, c["external"], 17, 700)
    wire(svg, "flow", "worker", "M255 248 H333", c["worker"], 294, 238)
    wire(svg, "worker", "runtime", "M546 248 H624", c["runtime"], 585, 238)
    wire(svg, "runtime", "bedrock", "M837 248 H915", c["model"], 876, 238, optional=True)
    wire(svg, "worker", "graph", "M440 204 V170 H1203", c["optional"], 782, 159, optional=True)
    wire(svg, "runtime", "anthropic", "M734 298 V356 H1203", c["direct"], 954, 344)
    add(svg, "path", d="M48 389H1128", stroke="#c1cbd6")
    text(svg, 48, 423, c["support"], 18, 700)
    for node in data["nodes"]:
        component(svg, node)
    text(svg, 28, 592, c["legend"], 15, 400)
    ET.indent(svg)
    return ET.tostring(svg, encoding="unicode") + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check the SVGs without writing")
    args = parser.parse_args()
    for lang in ("fr", "en"):
        data = json.loads((ROOT / f"aws-definition.{lang}.json").read_text())
        ids = [node["id"] for node in data["nodes"]]
        if ids != list(POSITIONS):
            raise ValueError(f"{lang}: unexpected node IDs or order")
        svg = render(data, lang)
        path = ROOT / ("aws-en.svg" if lang == "en" else "aws.svg")
        if args.check:
            if not path.exists() or path.read_text() != svg:
                parser.exit(1, f"Stale diagram: {path}\n")
        else:
            path.write_text(svg)


if __name__ == "__main__":
    main()
