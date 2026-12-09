"""Render both editions of the GitHub Pages guide. No build dependencies."""
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree

DOCS = Path(__file__).resolve().parents[1] / "docs"
REPO = "https://github.com/Sundaravelss/reservation_agent"
BLOB = REPO + "/blob/main/"
ACCOR_LOGO = "https://images.group.accor.com/yrj0orc8tx24/7AvkRurt3J3B5kzDA6r9SS/0979bd2c6c093a3fd4dfc33c3dd8ca8a/logo.svg"
SECTIONS = ("overview", "workflow", "runtime", "memory", "governance", "quality")

COPY = {
    "en": {
        "groups": ["Understand the agent", "System design", "Quality and operations"],
        "capabilities": "What the agent can do", "scope": "Prototype scope",
        "read_flow": "Follow an enquiry", "read_atlas": "View architecture diagrams",
        "nav": ["Overview", "Enquiry workflow", "System architecture", "Case state and memory", "Guardrails and commercial controls", "Evaluation and observability"],
        "interactive": "Explore the diagram", "prototype": "Independent prototype",
        "component": "Component", "all": "All components", "prev": "Previous", "next": "Next",
        "notes": "Design notes", "pdf": "Three-diagram PDF (French)",
        "workflow_guide": "Inside the LangGraph workflow", "diagram_links": "Diagrams", "toc": "In this section", "diagrams": "System architecture",
        "source": "Source code", "navtitle": "In this guide", "brand": "Engineering guide", "section": "Operating model", "mobile": "Contents", "skip": "Skip to content",
        "evidence": "Source", "top": "Back to top", "controls": "Change language",
        "foot": "Independent engineering prototype using fictional hotel inventory.", "skipdiagram": "Read the decision flow",
        "test": "Evaluation cycle", "cycle": ["Label example enquiries", "Compare baseline and candidate", "Inspect regressions", "Review changes before release"],
    },
    "fr": {
        "groups": ["Comprendre l’agent", "Conception du système", "Qualité et exploitation"],
        "capabilities": "Ce que l’agent peut faire", "scope": "Périmètre du prototype",
        "read_flow": "Suivre une demande", "read_atlas": "Voir les schémas d’architecture",
        "nav": ["Vue d’ensemble", "Parcours d’une demande", "Architecture du système", "État et mémoire du dossier", "Garde-fous et règles commerciales", "Évaluation et observabilité"],
        "interactive": "Explorer le schéma", "prototype": "Prototype indépendant",
        "component": "Composant", "all": "Tous les composants", "prev": "Précédent", "next": "Suivant",
        "notes": "Notes de conception", "pdf": "PDF des trois schémas",
        "workflow_guide": "Le parcours LangGraph (en anglais)", "diagram_links": "Schémas", "toc": "Dans cette section", "diagrams": "Architecture du système",
        "source": "Code source", "navtitle": "Dans ce guide", "brand": "Guide technique", "section": "Fonctionnement", "mobile": "Sommaire", "skip": "Aller au contenu",
        "evidence": "Source", "top": "Haut de page", "controls": "Changer de langue",
        "foot": "Prototype indépendant utilisant un inventaire hôtelier fictif.", "skipdiagram": "Lire le circuit de décision",
        "test": "Cycle d’évaluation", "cycle": ["Annoter des demandes", "Comparer référence et candidat", "Examiner les régressions", "Valider avant publication"],
    },
}

EVIDENCE = {
    "workflow": [("demo/local_graph.py", "LangGraph"), ("src/meetings_agent/inventory.py", "Inventory")],
    "runtime": [("infra/flow.tf", "Step Functions"), ("demo/runtime.py", "AgentCore"), ("src/meetings_agent/email_delivery.py", "Microsoft Graph")],
    "memory": [("demo/local_flow.py", "SQLite"), ("demo/local_graph.py", "LangGraph")],
    "governance": [("infra/guardrails-setup.md", "Bedrock Guardrails"), ("src/meetings_agent/policy.py", "Policy"), ("demo/chat_actions.py", "Review")],
    "quality": [("src/meetings_agent/reviewer.py", "Reviewer"), ("evals/qualification_gate.py", "Evaluations"), (".github/workflows/release.yml", "CI/CD")],
}

PLATES = {"workflow": "parcours", "runtime": "systeme", "quality": "qualite"}


def diagram(section, lang, c, definition):
    plate = definition["id"]
    suffix = "-en" if lang == "en" else ""
    file = f"architecture/{plate}{suffix}.svg"
    data = (DOCS / file).read_bytes()
    svg = ElementTree.fromstring(data)
    title = svg.findtext("{http://www.w3.org/2000/svg}title")
    summary = svg.findtext("{http://www.w3.org/2000/svg}desc")
    if not title or not summary:
        raise ValueError(f"{file} requires a localized title and description")
    nodes = definition["nodes"]
    drawing_ids = [group.get("data-node") for group in svg.iter() if "data-node" in group.attrib]
    if drawing_ids != [node["id"] for node in nodes]:
        raise ValueError(f"{file} differs from its component list; regenerate the diagrams")
    # Standalone SVG styles become document-wide when inserted into an HTML page.
    inline_svg = data.decode("utf-8").strip().replace("<style>", f"<style>@scope (#diagram-{section}) {{").replace("</style>", "}</style>")
    options = "".join(f'<option value="{escape(n["id"])}">{escape(n["name"])}</option>' for n in nodes)
    entries = "".join(
        f'<div data-component="{escape(n["id"])}"><strong>{escape(n["name"])}</strong>'
        f'<p>{escape(n["detail"])}</p><small>{c["evidence"]} · {escape(n["source"])}</small></div>'
        for n in nodes
    )
    notes = "".join(f'<dt>{escape(label)}</dt><dd>{escape(note)}</dd>' for label, note in definition["notes"])
    pdf = f'<div class="figure-links"><a href="architecture/architecture-agent.pdf" hreflang="fr" download>{c["pdf"]}</a></div>' if section == "runtime" else ""
    return f'''<figure class="technical-figure" id="diagram-{section}">
<div class="diagram-scroll" role="region" tabindex="0" aria-label="{escape(title)}">{inline_svg}</div>
<figcaption>{escape(summary)}</figcaption>
<details class="diagram-reader"><summary>{c["interactive"]}</summary>
<div class="component-toolbar" hidden><label>{c["component"]} <select><option value="">{c["all"]}</option>{options}</select></label>
<button type="button" data-step="-1">{c["prev"]}</button><button type="button" data-step="1">{c["next"]}</button></div>
<div class="component-list">{entries}</div></details>
<details class="diagram-notes"><summary>{c["notes"]}</summary><dl>{notes}</dl></details>
{pdf}</figure>'''


def aws_architecture(lang, c, runtime, points, case_diagram):
    content = runtime["aws"]
    definition = json.loads((DOCS / "architecture" / f"aws-definition.{lang}.json").read_text())
    heading, intro = content["aws"]
    return (f'<h3 id="aws-architecture" data-outline>{escape(heading)}</h3><p>{escape(intro)}</p>'
            + diagram("aws", lang, c, definition)
            + f'<h3 id="component-choices" data-outline>{escape(content["choices"])}</h3>{points}'
            + f'<h3 id="case-architecture" data-outline>{escape(content["case"])}</h3>{case_diagram}')


def section_links(key, c, lang):
    assets = EVIDENCE.get(key, [])
    if not assets:
        return ""
    translations = {"Inventory":"Inventaire", "Policy":"Politique", "Reviewer":"Réviseur", "Review":"Validation", "Bedrock Guardrails":"Garde-fous Bedrock", "Evaluations":"Évaluations"}
    links = "".join(f'<a href="{BLOB}{path}">{escape(translations.get(label,label) if lang=="fr" else label)} ↗</a>' for path,label in assets)
    return f'<div class="evidence"><span>{c["evidence"]}</span>{links}</div>'

def navigation(c):
    links = [
        f'<a href="#{key}"><span class="nav-number" aria-hidden="true">{i:02}</span><span>{escape(label)}</span></a>'
        for i, (key, label) in enumerate(zip(SECTIONS, c["nav"]), 1)
    ]
    groups = (links[:2], links[2:5], links[5:])
    return "".join(
        f'<div class="nav-block"><p>{label}</p>{"".join(items)}</div>'
        for label, items in zip(c["groups"], groups)
    )


def chapter_heading(level, number, title, heading_id=""):
    id_attribute = f' id="{heading_id}"' if heading_id else ""
    return (f'<h{level}{id_attribute} class="chapter-heading">'
            f'<span class="chapter-number">{number:02}</span> <span>{escape(title)}</span></h{level}>')


def overview_section(overview, c, data):
    links = (("workflow", data["workflow"]["diagram_link"]),
             ("aws-architecture", data["runtime"]["aws"]["aws"][0]),
             ("case-architecture", data["runtime"]["diagram_link"]),
             ("quality", data["quality"]["diagram_link"]))
    diagrams = " · ".join(f'<a href="#{anchor}">{escape(label)}</a>' for anchor, label in links)
    capabilities = "".join(
        f'<li><strong>{escape(point["label"])}</strong> {escape(point["text"])}</li>'
        for point in overview["points"]
    )
    return f'''<section class="chapter overview" id="overview" aria-labelledby="guide-title">
{chapter_heading(1, 1, c["nav"][0], "guide-title")}
<p class="lead">{escape(overview["intro"])}</p><p class="mission">{escape(overview["mission"])}</p>
<p class="diagram-index"><strong>{c["diagram_links"]}</strong> {diagrams} · <a href="architecture/langgraph.html">{c["workflow_guide"]}</a></p>
<p id="capabilities" data-outline class="subheading"><strong>{c["capabilities"]}</strong></p><ul class="capabilities">{capabilities}</ul>
<p class="scope"><strong id="prototype-scope" data-outline>{c["scope"]}</strong> {escape(overview["scope"])}</p></section>'''


def asset_url(path):
    digest = sha256((DOCS / path).read_bytes()).hexdigest()[:12]
    return f"{path}?v={digest}"


def render(lang):
    c = COPY[lang]
    data = json.loads((DOCS / f"guide.{lang}.json").read_text())
    if set(data) != set(SECTIONS):
        raise ValueError(f"{lang}: incomplete section list")
    nav = navigation(c)
    overview = data["overview"]
    plates = json.loads((DOCS / "architecture" / f"plates.{lang}.json").read_text())
    sections = [overview_section(overview, c, data)]
    for number, key in enumerate(SECTIONS[1:], 2):
        s = data[key]
        title = s["title"]
        points = "".join(
            f'<h3 id="{key}-{index}" data-outline>{escape(point["label"])}</h3><p>{escape(point["text"])}</p>'
            for index, point in enumerate(s["points"], 1)
        )
        more = ""
        if key == "quality":
            more = f'<aside class="cycle"><h3>{c["test"]}</h3><ol>'+''.join(f'<li>{step}</li>' for step in c["cycle"])+'</ol></aside>'
        illustration = diagram(key, lang, c, plates[PLATES[key]]) if key in PLATES else ""
        if key == "runtime":
            components = "".join(
                f'<li><h4 id="{escape(point.get("anchor", f"runtime-{index}"), quote=True)}" data-outline>'
                f'{escape(point["label"])}</h4><p>{escape(point["text"])}</p></li>'
                for index, point in enumerate(s["points"], 1)
            )
            illustration = aws_architecture(lang, c, s, f'<ul class="architecture-components" role="list">{components}</ul>', illustration)
            points = ""
        heading = chapter_heading(2, number, title)
        sections.append(f'<section class="chapter" id="{key}">{heading}<p class="intro">{escape(s["intro"])}</p>{illustration}{points}{more}{section_links(key,c,lang)}</section>')
    langnav = "".join(f'<a href="{file}" lang="{k}" hreflang="{k}" data-lang="{k}" aria-label="{label}"'+(' aria-current="true"' if k==lang else '')+f'>{k.upper()}</a>' for k,file,label in [('en','index.html','English'),('fr','fr.html','Français')])
    return f'''<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(overview["title"])} · Meetings &amp; Events</title><meta name="description" content="{escape(overview["intro"])}"><link rel="alternate" hreflang="en" href="index.html"><link rel="alternate" hreflang="fr" href="fr.html"><link rel="stylesheet" href="{asset_url('assets/guide.css')}"><script defer src="{asset_url('assets/guide.js')}"></script></head><body id="top">
<a class="skip" href="#content">{c["skip"]}</a><header class="site-header"><div class="bar"><a class="brand" href="#top"><img class="corporate-logo" src="{ACCOR_LOGO}" width="94" height="77" alt="Accor"><span class="brand-copy"><strong>Meetings &amp; Events</strong><small>{c["prototype"]}</small></span></a><div class="head-links"><nav aria-label="{c["controls"]}" class="language">{langnav}</nav><a class="source" href="{REPO}">GitHub <span aria-hidden="true">↗</span></a></div></div><nav class="edition" aria-label="{c["brand"]}"><a href="#overview" aria-current="page">{c["nav"][0]}</a><a href="#runtime">{c["diagrams"]}</a></nav></header>
<div class="layout"><aside class="rail"><div class="nav-group"><nav aria-label="{c["navtitle"]}">{nav}</nav></div></aside><main id="content">
<details class="mobile-nav"><summary>{c["mobile"]}</summary><nav aria-label="{c["navtitle"]}">{nav}</nav></details>
{''.join(sections)}
<footer><span>{c["foot"]}</span><a href="#top">{c["top"]} ↑</a></footer></main>
<aside class="on-page"><div><p class="toc-name" id="toc-label">{c["toc"]}</p><nav id="toc" aria-labelledby="toc-label"><a href="#capabilities">{c["capabilities"]}</a><a href="#prototype-scope">{c["scope"]}</a></nav></div></aside></div></body></html>
'''

if __name__ == "__main__":
    check = "--check" in sys.argv
    for generator in ("aws-diagram.py", "pilot-diagram.py"):
        args = [sys.executable, str(DOCS / "architecture" / generator)]
        subprocess.run(args + (["--check"] if check else []), check=True)
    for language, name in (("en", "index.html"), ("fr", "fr.html")):
        path = DOCS / name
        output = render(language)
        if check:
            if not path.is_file() or path.read_text() != output:
                raise SystemExit(f"Regenerate {name} with python scripts/build_guide.py")
        else:
            path.write_text(output)
