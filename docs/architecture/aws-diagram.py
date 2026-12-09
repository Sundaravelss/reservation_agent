"""Generate bilingual standalone AWS SVG downloads from their plate definitions."""
import argparse
from base64 import b64encode
import json
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
NS = "http://www.w3.org/2000/svg"
POSITIONS = {
    "browser": (25, 141, 212), "graph": (25, 366, 212), "proxy": (280, 269, 220),
    "queue": (540, 207, 226), "flow": (898, 207, 240),
    "runtime": (898, 359, 240), "store": (1280, 207, 182),
    "review": (898, 511, 240), "delivery": (25, 511, 212),
    "secrets": (25, 733, 260), "ecr": (320, 733, 260), "logs": (615, 733, 260),
    "agentobs": (910, 733, 260), "langfuse": (1200, 733, 255),
    "guardrails": (540, 511, 240), "model": (1280, 511, 182),
}
PALETTE = dict.fromkeys(POSITIONS, "#087288")
ICONS = {key: key + ".svg" for key in POSITIONS}
ICONS.update(proxy="worker.svg", graph="graph.png", delivery="graph.png", agentobs="runtime.svg", guardrails="bedrock.svg", model="bedrock.svg")


def add(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {key.replace("_", "-"): str(value) for key, value in attrs.items()})


def text(parent, x, y, value, size=17, weight=400, color="#26374c", **attrs):
    add(parent, "text", x=x, y=y, font_size=size, font_weight=weight, fill=color, **attrs).text = value


def wire(svg, start, end, path, caption, x, y, optional=False):
    style = {"stroke_dasharray": "6 5"} if optional else {}
    add(svg, "path", d=path, fill="none", stroke="#54647b", stroke_width=2, data_from=start, data_to=end,
        marker_end="url(#aws-arrow)", **style)
    text(svg, x, y, caption, 13, 600, text_anchor="middle")


def icon(parent, filename, x, y, size):
    path = ROOT / "aws-icons" / filename
    mime = "image/png" if path.suffix == ".png" else "image/svg+xml"
    uri = f"data:{mime};base64," + b64encode(path.read_bytes()).decode("ascii")
    add(parent, "image", x=x, y=y, width=size, height=size, href=uri)


def component(svg, node):
    ident = node["id"]
    x, y, width = POSITIONS[ident]
    group = add(svg, "g", **{"class": "node", "data_node": ident}, transform=f"translate({x} {y})",
                aria_label=node["name"] + " · " + node["status"])
    add(group, "title").text = node["name"] + " · " + node["detail"]
    planned = ident in {"graph", "queue"}
    style = {"stroke_dasharray": "5 4"} if planned else {}
    add(group, "rect", **{"class": "box"}, width=width, height=106, rx=8, fill="#ffffff", stroke="#a9b5c3", **style)
    add(group, "rect", x=1, y=12, width=4, height=70, rx=2, fill=PALETTE[ident])
    icon(group, ICONS[ident], 16, -18, 29)
    text(group, 16, 28, node["name"], 14 if ident in {"graph", "delivery"} else 17, 700, "#18283c")
    for y, key in zip((48, 65, 82), ("line1", "line2", "line3")):
        text(group, 16, y, node[key], 12 if width < 200 else 13, 500)
    text(group, 16, 99, node["status"], 10, 700, "#7b5424" if planned else "#087288")


def render(data, lang):
    c = data["captions"]
    svg = ET.Element("svg", {"xmlns": NS, "width": "1480", "height": "867", "viewBox": "0 0 1480 867",
                             "role": "img", "aria-labelledby": "aws-title aws-desc", "lang": lang,
                             "font-family": "Arial, Helvetica, sans-serif"})
    add(svg, "title", id="aws-title").text = data["title"]
    add(svg, "desc", id="aws-desc").text = data["summary"]
    defs = add(svg, "defs")
    marker = add(defs, "marker", id="aws-arrow", markerWidth=7, markerHeight=7,
                 refX=6, refY=3.5, orient="auto")
    add(marker, "path", d="M0 0 7 3.5 0 7Z", fill="#54647b")
    add(svg, "rect", width=1480, height=867, fill="#ffffff")
    add(svg, "rect", width=1480, height=84, fill="#17283c")
    text(svg, 30, 25, c["eyebrow"], 11, 700, "#cadefa", letter_spacing=1.5)
    text(svg, 30, 60, data["title"], 31, 700, "#ffffff")
    text(svg, 30, 114, c["region"], 16, 600)
    text(svg, 1449, 114, c["legend"], 13, 500, text_anchor="end")
    wire(svg, "browser", "proxy", "M237 188 H258 V292 H276", "", 0, 0)
    wire(svg, "graph", "proxy", "M237 419 H258 V340 H276", "", 0, 0, optional=True)
    wire(svg, "proxy", "queue", "M500 293 H519 V254 H536", "", 0, 0, optional=True)
    wire(svg, "proxy", "runtime", "M500 339 H519 V406 H894", c["direct_chat"], 646, 394)
    wire(svg, "queue", "flow", "M766 254 H894", "EventBridge Pipes", 832, 241, optional=True)
    icon(svg, "pipes.svg", 819, 198, 26)
    wire(svg, "flow", "runtime", "M1018 313 V355", c["invoke"], 1098, 334)
    wire(svg, "flow", "store", "M1138 254 H1276", c["save"], 1209, 241, optional=True)
    wire(svg, "runtime", "store", "M1138 406 H1371 V317", c["checkpoint"], 1255, 394)
    wire(svg, "runtime", "review", "M1018 465 V507", c["draft"], 1102, 486)
    wire(svg, "runtime", "guardrails", "M898 432 H842 V493 H660 V507", c["guard"], 742, 481)
    wire(svg, "runtime", "model", "M1138 441 H1214 V564 H1276", c["model"], 1220, 551)
    wire(svg, "review", "delivery", "M898 610 H860 V635 H131 V621", c["approved"], 450, 628)
    add(svg, "path", d="M25 659H1450", stroke="#c1cbd6")
    text(svg, 40, 696, c["support"], 20, 700)
    for node in data["nodes"]:
        component(svg, node)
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
