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
SECTIONS = ("overview", "workflow", "runtime", "memory", "governance", "quality", "operations", "interview")

COPY = {
    "en": {
        "groups": ["Getting started", "Agent design", "Evaluation and operations"],
        "capabilities": "What the agent can do", "scope": "Prototype scope",
        "read_flow": "Follow an enquiry", "read_atlas": "View architecture diagrams",
        "nav": ["Overview", "How it works", "System architecture", "State and memory", "Commercial controls", "Evaluation and feedback", "Run and observe", "Interview questions"],
        "interactive": "Explore the diagram", "full_size": "Download full-size SVG", "prototype": "Independent prototype",
        "component": "Component", "all": "All components", "prev": "Previous", "next": "Next",
        "notes": "Design notes", "pdf": "Three-diagram PDF (French)",
        "diagram_links": "Diagrams", "toc": "In this section", "diagrams": "System architecture", "manual": "Engineering handbook",
        "source": "Source code", "navtitle": "In this guide", "brand": "Engineering guide", "section": "Operating model", "mobile": "Contents", "skip": "Skip to content",
        "atlas": "Explore the system architecture", "atlas_sub": "Components, integrations and implementation evidence",
        "handbook": "Open the engineering handbook", "handbook_sub": "Setup, evaluation gates and interview answers",
        "run": "Run the conversation locally", "offline": "The scenario stops at a commercial decision and prints the case ID. Open the local interface at port 8081 to resume it.",
        "evidence": "Implementation", "further": "Further reading", "top": "Back to top", "controls": "Change language",
        "foot": "Independent engineering prototype using fictional hotel inventory.", "skipdiagram": "Read the decision flow",
        "observ": "Where to look for evidence", "metrics": [("Agent behaviour", "Langfuse", "Inspect generated responses, model latency, token usage and the scores attached to a trace."), ("Service health", "AgentCore / CloudWatch", "Inspect runtime sessions, invocations and service failures once telemetry is enabled in AWS.")],
        "test": "Evaluation cycle", "cycle": ["Label example enquiries", "Compare baseline and candidate", "Inspect regressions", "Review changes before release"],
    },
    "fr": {
        "groups": ["Prise en main", "Conception de l’agent", "Évaluation et exploitation"],
        "capabilities": "Ce que l’agent peut faire", "scope": "Périmètre du prototype",
        "read_flow": "Suivre une demande", "read_atlas": "Voir les schémas d’architecture",
        "nav": ["Vue d’ensemble", "Fonctionnement de l’agent", "Architecture du système", "État et mémoire", "Contrôles commerciaux", "Évaluation et retours", "Exécution et observabilité", "Questions d’entretien"],
        "interactive": "Explorer le schéma", "full_size": "Télécharger le SVG en taille réelle", "prototype": "Prototype indépendant",
        "component": "Composant", "all": "Tous les composants", "prev": "Précédent", "next": "Suivant",
        "notes": "Notes de conception", "pdf": "PDF des trois schémas",
        "diagram_links": "Schémas", "toc": "Dans cette section", "diagrams": "Architecture du système", "manual": "Manuel technique",
        "source": "Code source", "navtitle": "Dans ce guide", "brand": "Guide technique", "section": "Fonctionnement", "mobile": "Sommaire", "skip": "Aller au contenu",
        "atlas": "Explorer l’architecture du système", "atlas_sub": "Composants, intégrations et références au code",
        "handbook": "Ouvrir le manuel technique", "handbook_sub": "Configuration, critères de livraison et préparation à l’entretien",
        "run": "Exécuter la conversation en local", "offline": "Le scénario s’arrête à la décision commerciale et affiche l’identifiant du dossier. Ouvrez l’interface locale sur le port 8081 pour le reprendre.",
        "evidence": "Implémentation", "further": "Pour approfondir", "top": "Haut de page", "controls": "Changer de langue",
        "foot": "Prototype indépendant utilisant un inventaire hôtelier fictif.", "skipdiagram": "Lire le circuit de décision",
        "observ": "Où consulter les preuves", "metrics": [("Comportement de l’agent", "Langfuse", "Consulter les réponses, la latence du modèle, les jetons et les scores associés à une trace."), ("Santé du service", "AgentCore / CloudWatch", "Examiner les sessions, les invocations et les erreurs du service après activation de la télémétrie AWS.")],
        "test": "Cycle d’évaluation", "cycle": ["Annoter des demandes", "Comparer référence et candidat", "Examiner les régressions", "Valider avant publication"],
    },
}

EVIDENCE = {
    "workflow": [("demo/local_graph.py", "LangGraph"), ("src/meetings_agent/inventory.py", "Inventory")],
    "runtime": [("infra/flow.tf", "Step Functions"), ("demo/runtime.py", "AgentCore"), ("demo/worker.py", "Microsoft Graph")],
    "memory": [("demo/local_flow.py", "SQLite"), ("demo/local_graph.py", "LangGraph")],
    "governance": [("src/meetings_agent/policy.py", "Policy"), ("src/meetings_agent/language.py", "FR / EN")],
    "quality": [("src/meetings_agent/reviewer.py", "Reviewer"), ("evals/qualification_gate.py", "Evaluations"), (".github/workflows/release.yml", "CI/CD")],
    "operations": [("src/meetings_agent/telemetry.py", "OpenTelemetry"), ("observability/langfuse-dashboard.json", "Langfuse")],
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
    version = sha256(data).hexdigest()[:12]
    # Standalone SVG styles become document-wide when inserted into an HTML page.
    inline_svg = data.decode("utf-8").strip().replace("<style>", f"<style>@scope (#diagram-{section}) {{").replace("</style>", "}</style>")
    options = "".join(f'<option value="{escape(n["id"])}">{escape(n["name"])}</option>' for n in nodes)
    evidence = c["evidence"]
    if section == "pilot":
        evidence = "Design reference" if lang == "en" else "Référence de conception"
    entries = "".join(
        f'<div data-component="{escape(n["id"])}"><strong>{escape(n["name"])} · {escape(n["status"])}</strong>'
        f'<p>{escape(n["detail"])}</p><small>{evidence} · {escape(n["source"])}</small></div>'
        for n in nodes
    )
    notes = "".join(f'<dt>{escape(label)}</dt><dd>{escape(note)}</dd>' for label, note in definition["notes"])
    pdf = f'<a href="architecture/architecture-agent.pdf" hreflang="fr" download>{c["pdf"]}</a>' if section == "runtime" else ""
    view = ""
    if section in ("aws", "pilot"):
        label = "Open full-size diagram" if lang == "en" else "Ouvrir le schéma en grand"
        hint = "Scroll sideways to read all components" if lang == "en" else "Faites défiler le schéma horizontalement"
        view = f'<div class="figure-tools"><span>{hint}</span><a href="{file}?v={version}" target="_blank" rel="noopener">{label} ↗</a></div>'
    return f'''<figure class="technical-figure" id="diagram-{section}">
{view}<div class="diagram-scroll" role="region" tabindex="0" aria-label="{escape(title)}">{inline_svg}</div>
<figcaption>{escape(summary)}</figcaption>
<details class="diagram-reader"><summary>{c["interactive"]}</summary>
<div class="component-toolbar" hidden><label>{c["component"]} <select><option value="">{c["all"]}</option>{options}</select></label>
<button type="button" data-step="-1">{c["prev"]}</button><button type="button" data-step="1">{c["next"]}</button></div>
<div class="component-list">{entries}</div></details>
<details class="diagram-notes"><summary>{c["notes"]}</summary><dl>{notes}</dl></details>
<div class="figure-links"><a href="{file}?v={version}" download>{c["full_size"]}</a>{pdf}</div></figure>'''


def aws_architecture(lang, c, runtime):
    content = runtime["aws"]
    parts = []
    for plate, anchor in (("aws", "aws-architecture"), ("pilot", "aws-pilot")):
        definition = json.loads((DOCS / "architecture" / f"{plate}-definition.{lang}.json").read_text())
        heading, intro = content[plate]
        parts.append(f'<h3 id="{anchor}" data-outline>{escape(heading)}</h3><p>{escape(intro)}</p>')
        parts.append(diagram(plate, lang, c, definition))
    parts.append(f'<h3 id="component-choices" data-outline>{escape(content["choices"])}</h3>')
    parts.append('<dl class="component-choices">')
    for item in content["decisions"]:
        links = " · ".join(f'<a href="{escape(url, quote=True)}">{escape(label)}</a>' for label, url in item["links"])
        parts.append(f'<div><dt>{escape(item["label"])}</dt><dd>{escape(item["text"])} <span>{links}</span></dd></div>')
    parts.append(f'</dl><h3 id="case-architecture" data-outline>{escape(content["case"])}</h3>')
    return "".join(parts)


def section_links(key, c, lang):
    assets = EVIDENCE.get(key, [])
    if not assets:
        return ""
    translations = {"Inventory":"Inventaire", "Policy":"Politique", "Reviewer":"Réviseur", "Evaluations":"Évaluations"}
    links = "".join(f'<a href="{BLOB}{path}">{escape(translations.get(label,label) if lang=="fr" else label)} ↗</a>' for path,label in assets)
    return f'<div class="evidence"><span>{c["evidence"]}</span>{links}</div>'

def resources(c, lang):
    files = ("#runtime", BLOB+f"docs/preparation/ENGINEERING-GUIDE.{lang}.md")
    cards = []
    for href, name in zip(files, ("atlas", "handbook")):
        cards.append(f'<a class="resource" href="{href}"><span><strong>{c[name]}</strong><small>{c[name+"_sub"]}</small></span><b aria-hidden="true">↗</b></a>')
    return '<div class="resources">'+''.join(cards)+'</div>'

def navigation(c):
    links = [f'<a href="#{key}">{label}</a>' for key, label in zip(SECTIONS, c["nav"])]
    groups = (links[:2], links[2:5], links[5:])
    return "".join(
        f'<div class="nav-block"><p>{label}</p>{"".join(items)}</div>'
        for label, items in zip(c["groups"], groups)
    )


def overview_section(overview, c, data):
    links = (("workflow", data["workflow"]["diagram_link"]),
             ("aws-architecture", data["runtime"]["aws"]["aws"][0]),
             ("aws-pilot", data["runtime"]["aws"]["pilot"][0]),
             ("case-architecture", data["runtime"]["diagram_link"]),
             ("quality", data["quality"]["diagram_link"]))
    diagrams = " · ".join(f'<a href="#{anchor}">{escape(label)}</a>' for anchor, label in links)
    capabilities = "".join(
        f'<li><strong>{escape(point["label"])}</strong> {escape(point["text"])}</li>'
        for point in overview["points"]
    )
    return f'''<section class="chapter overview" id="overview" aria-labelledby="guide-title">
<h1 id="guide-title">{c["nav"][0]}</h1>
<p class="lead">{escape(overview["intro"])}</p><p class="mission">{escape(overview["mission"])}</p>
<p class="diagram-index"><strong>{c["diagram_links"]}</strong> {diagrams}</p>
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
    for key in SECTIONS[1:]:
        s = data[key]
        title = s["title"]
        points = "".join(
            f'<h3 id="{key}-{index}" data-outline>{escape(point["label"])}</h3><p>{escape(point["text"])}</p>'
            for index, point in enumerate(s["points"], 1)
        )
        more = ""
        if key == "quality":
            more = f'<aside class="cycle"><h3>{c["test"]}</h3><ol>'+''.join(f'<li>{step}</li>' for step in c["cycle"])+'</ol></aside>'
        elif key == "operations":
            metrics = "".join(f'<div><small>{a}</small><strong>{b}</strong><p>{d}</p></div>' for a,b,d in c["metrics"])
            more = f'''<h3>{c["run"]}</h3><pre><code>uv sync --locked --extra ci --python 3.12
ENGINE=simulation .venv/bin/python -m demo.scenario
ENGINE=simulation .venv/bin/python -m demo.local_api</code></pre><p>{c["offline"]}</p><h3>{c["observ"]}</h3><div class="metrics">{metrics}</div>'''
        elif key == "interview":
            more = resources(c, lang)
        illustration = diagram(key, lang, c, plates[PLATES[key]]) if key in PLATES else ""
        if key == "runtime":
            illustration = aws_architecture(lang, c, s) + illustration
        sections.append(f'<section class="chapter" id="{key}"><h2>{escape(title)}</h2><p class="intro">{escape(s["intro"])}</p>{illustration}{points}{more}{section_links(key,c,lang)}</section>')
    langnav = "".join(f'<a href="{file}" lang="{k}" hreflang="{k}" data-lang="{k}" aria-label="{label}"'+(' aria-current="true"' if k==lang else '')+f'>{k.upper()}</a>' for k,file,label in [('en','index.html','English'),('fr','fr.html','Français')])
    manual_link = f'<a href="{BLOB}docs/preparation/ENGINEERING-GUIDE.{lang}.md">{c["manual"]}</a>'
    reference_links = f'<a href="#runtime">{c["diagrams"]}</a>{manual_link}'
    return f'''<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(overview["title"])} · Meetings &amp; Events</title><meta name="description" content="{escape(overview["intro"])}"><link rel="alternate" hreflang="en" href="index.html"><link rel="alternate" hreflang="fr" href="fr.html"><link rel="stylesheet" href="{asset_url('assets/guide.css')}"><script defer src="{asset_url('assets/guide.js')}"></script></head><body id="top">
<a class="skip" href="#content">{c["skip"]}</a><header class="site-header"><div class="bar"><a class="brand" href="#top"><img class="corporate-logo" src="{ACCOR_LOGO}" width="94" height="77" alt="Accor"><span class="brand-copy"><strong>Meetings &amp; Events</strong><small>{c["prototype"]}</small></span></a><div class="head-links"><nav aria-label="{c["controls"]}" class="language">{langnav}</nav><a class="source" href="{REPO}">GitHub <span aria-hidden="true">↗</span></a></div></div><nav class="edition" aria-label="{c["brand"]}"><a href="#overview" aria-current="page">{c["nav"][0]}</a>{reference_links}</nav></header>
<div class="layout"><aside class="rail"><div class="nav-group"><nav aria-label="{c["navtitle"]}">{nav}</nav></div></aside><main id="content">
<details class="mobile-nav"><summary>{c["mobile"]}</summary><nav aria-label="{c["navtitle"]}">{nav}<div class="nav-block"><p>{c["further"]}</p>{manual_link}</div></nav></details>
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
