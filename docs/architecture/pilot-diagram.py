"""Generate the two localized views of the proposed live email pilot."""
import argparse
import json
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
POSITIONS = {
    "notice": (16, 120, 194), "ingress": (258, 120, 211), "queue": (501, 120, 210),
    "runtime": (744, 120, 202), "inventory": (1005, 120, 242),
    "scheduler": (501, 234, 210), "checkpoint": (744, 234, 202), "sales": (1005, 234, 242),
    "outbox": (501, 348, 210), "sender": (258, 348, 211), "delivery": (16, 348, 194),
}
# Keep the Graph mailbox on the left at both ends of the lifecycle.
EDGES = (
    ("notice", "ingress", "M210 159 H252"),
    ("ingress", "queue", "M469 159 H495"),
    ("queue", "runtime", "M711 159 H738"),
    ("runtime", "inventory", "M952 147 H999"),
    ("runtime", "sales", "M952 176 H979 V273 H999"),
    ("runtime", "checkpoint", "M845 204 V228"),
    ("scheduler", "queue", "M606 234 V204"),
    ("runtime", "outbox", "M744 183 H727 V387 H717"),
    ("outbox", "sender", "M501 387 H475"),
    ("sender", "delivery", "M258 387 H216"),
)
RETURN_EDGES = {"inventory", "sales", "checkpoint"}


def element(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k.replace("_", "-"): str(v) for k, v in attrs.items()})


def text(parent, x, y, label, size, weight=400, color="#26364a", **attrs):
    element(parent, "text", x=x, y=y, fill=color, font_size=size, font_weight=weight, **attrs).text = label


def render(data, lang):
    captions = data["captions"]
    svg = ET.Element("svg", {
        "xmlns": "http://www.w3.org/2000/svg", "width": "1264", "height": "483",
        "viewBox": "0 0 1264 483", "role": "img", "aria-labelledby": "pilot-title pilot-desc",
        "lang": lang, "font-family": "Arial, Helvetica, sans-serif",
    })
    element(svg, "title", id="pilot-title").text = data["title"]
    element(svg, "desc", id="pilot-desc").text = data["summary"]
    marker = element(element(svg, "defs"), "marker", id="pilot-arrow", markerWidth=6, markerHeight=6,
                     refX=5, refY=3, viewBox="0 0 6 6", orient="auto-start-reverse")
    element(marker, "path", d="M0 0 6 3 0 6Z", fill="#506078")
    element(svg, "rect", width=1264, height=483, fill="white")
    text(svg, 16, 43, data["title"], 29, 650, "#17283c")
    element(svg, "path", d="M16 62 H1247", stroke="#ccd4df")
    element(svg, "rect", x=235, y=75, width=734, height=368, fill="#f3f6fa",
            stroke="#8797a9", rx=9)
    for x, label in ((16, "outlook"), (258, "aws"), (1005, "partners")):
        text(svg, x, 102, captions[label], 17, 650)

    for source, target, route in EDGES:
        attrs = {"marker_start": "url(#pilot-arrow)"} if target in RETURN_EDGES else {}
        element(svg, "path", d=route, fill="none", stroke="#506078", stroke_width=2,
                marker_end="url(#pilot-arrow)", data_from=source, data_to=target, **attrs)
    for node in data["nodes"]:
        ident = node["id"]
        x, y, w = POSITIONS[ident]
        group = element(svg, "g", **{"class": "node"}, data_node=ident, transform=f"translate({x} {y})",
                        aria_label=f'{node["name"]} · {node["status"]}')
        element(group, "title").text = node["detail"]
        color = "#675098" if ident == "sales" else "#42775d" if ident == "inventory" else (
            "#4268a2" if ident in ("notice", "delivery") else "#316779")
        element(group, "rect", **{"class": "box"}, width=w, height=78, rx=6, fill="white", stroke="#aab6c3")
        element(group, "rect", x=1, y=10, width=3, height=58, rx=1.5, fill=color)
        text(group, 12, 23, node["name"], 17, 650, "#18283c")
        text(group, 12, 46, node["line1"], 14)
        text(group, 12, 65, node["line2"], 14, color="#435268")

    text(svg, 16, 469, captions["legend"], 14)
    ET.indent(svg)
    return ET.tostring(svg, encoding="unicode") + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check the generated files without writing")
    args = parser.parse_args()
    for lang, name in (("en", "pilot-en.svg"), ("fr", "pilot.svg")):
        data = json.loads((ROOT / f"pilot-definition.{lang}.json").read_text())
        if [node["id"] for node in data["nodes"]] != list(POSITIONS):
            parser.error(f"{lang}: node order differs from layout")
        result = render(data, lang)
        path = ROOT / name
        if args.check:
            if not path.is_file() or path.read_text() != result:
                parser.exit(1, f"Regenerate {path.name} with {Path(__file__).name}\n")
        else:
            path.write_text(result)


if __name__ == "__main__":
    main()
