"""Render both editions of the GitHub Pages guide. No build dependencies."""
from html import escape
import json
from pathlib import Path
import sys

DOCS = Path(__file__).resolve().parents[1] / "docs"
REPO = "https://github.com/Sundaravelss/reservation_agent"
BLOB = REPO + "/blob/main/"
SECTIONS = ("overview", "workflow", "runtime", "memory", "governance", "quality", "operations", "interview")

COPY = {
    "en": {
        "groups": ["Getting started", "Agent design", "Evaluation and operations"],
        "capabilities": "What the agent can do", "scope": "Prototype scope",
        "read_flow": "Follow an enquiry", "read_atlas": "View architecture diagrams",
        "nav": ["Overview", "How it works", "System architecture", "State and memory", "Commercial controls", "Evaluation and feedback", "Run and observe", "Interview questions"],
        "toc": "In this section", "diagrams": "Architecture diagrams", "manual": "Engineering handbook",
        "chart": "How a request reaches the right next step", "chart_type": "Decision flow",
        "diagram": [("INPUT", "Customer", "enquiry"), ("LANGGRAPH", "Extract facts", "Update the case"), ("POLICY", "Assess the", "next action"), ("ROUTINE", "Reply automatically", "Clarify or share availability"), ("COMMERCIAL", "Pause for sales review", "Approve, edit or refuse")],
        "caption": "An inventory check supplies evidence when the request is sufficiently detailed. A sales decision resumes the saved case at the version the reviewer approved.",
        "source": "Source code", "navtitle": "In this guide", "brand": "Engineering guide", "section": "Operating model", "mobile": "Contents", "skip": "Skip to content",
        "atlas": "Explore the architecture diagrams", "atlas_sub": "System boundaries, decision paths and the feedback loop",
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
        "toc": "Dans cette section", "diagrams": "Schémas d’architecture", "manual": "Manuel technique",
        "chart": "Comment l’agent choisit la suite à donner", "chart_type": "Circuit de décision",
        "diagram": [("ENTRÉE", "Demande", "du client"), ("LANGGRAPH", "Extraire les faits", "Actualiser le dossier"), ("POLITIQUE", "Déterminer", "la suite"), ("COURANT", "Répondre au client", "Précision ou disponibilité"), ("ENGAGEMENT", "Consulter le commercial", "Valider, corriger ou refuser")],
        "caption": "Lorsque la demande est suffisamment précise, l’agent vérifie le planning. La décision du commercial permet de reprendre le dossier à la version qu’il a validée.",
        "source": "Code source", "navtitle": "Dans ce guide", "brand": "Guide technique", "section": "Fonctionnement", "mobile": "Sommaire", "skip": "Aller au contenu",
        "atlas": "Explorer les schémas d’architecture", "atlas_sub": "Composants, décisions et boucle d’amélioration",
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

def graphic(c):
    coords = [(16, 86, 124), (171, 86, 150), (352, 86, 134), (545, 37, 220), (545, 137, 220)]
    nodes = []
    for i, ((x, y, width), labels) in enumerate(zip(coords, c["diagram"])):
        role, title, detail = (escape(s) for s in labels)
        style = ["entry", "agent", "policy", "routine", "review"][i]
        nodes.append(f'<g class="node {style}" transform="translate({x} {y})"><rect width="{width}" height="67" rx="8"/><text x="12" y="17" class="role">{role}</text><text x="12" y="39" class="node-title">{title}</text><text x="12" y="55" class="node-detail">{detail}</text></g>')
    edges = ["M140 119H167", "M321 119H348", "M486 119H511Q517 119 517 113V76Q517 70 523 70H541", "M486 119H511Q517 119 517 125V164Q517 170 523 170H541"]
    wires = "".join(f'<path d="{s}" marker-end="url(#arrow)"/>' for s in edges)
    mobile = "".join(f'<li><span>{escape(a)}</span><strong>{escape(b)} {escape(d)}</strong></li>' for a,b,d in c['diagram'][:3])
    ends = "".join(f'<li><span>{escape(a)}</span><strong>{escape(b)}</strong><small>{escape(d)}</small></li>' for a,b,d in c['diagram'][3:])
    return f'''<figure class="decision"><div class="diagram-head"><h3>{c["chart"]}</h3><span>{c["chart_type"]}</span></div>
<svg class="map" viewBox="0 20 784 201" role="img" aria-labelledby="map-title map-desc"><title id="map-title">{c["chart"]}</title><desc id="map-desc">{c["caption"]}</desc>
<defs><marker id="arrow" markerWidth="6" markerHeight="7" refX="5" refY="3.5" orient="auto"><path d="M0 0L6 3.5L0 7Z" fill="#86a8b2"/></marker></defs><g class="wires">{wires}</g>{''.join(nodes)}</svg>
<div class="mobile-map"><ol>{mobile}</ol><ul>{ends}</ul></div><figcaption>{c["caption"]}</figcaption></figure>'''

def section_links(key, c, lang):
    assets = EVIDENCE.get(key, [])
    if not assets:
        return ""
    translations = {"Inventory":"Inventaire", "Policy":"Politique", "Reviewer":"Réviseur", "Evaluations":"Évaluations"}
    links = "".join(f'<a href="{BLOB}{path}">{escape(translations.get(label,label) if lang=="fr" else label)} ↗</a>' for path,label in assets)
    return f'<div class="evidence"><span>{c["evidence"]}</span>{links}</div>'

def resources(c, lang):
    files = ("architecture/en.html" if lang == "en" else "architecture/index.html", BLOB+f"docs/preparation/ENGINEERING-GUIDE.{lang}.md")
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


def overview_section(overview, c):
    capabilities = "".join(
        f'<li><strong>{escape(point["label"])}</strong> {escape(point["text"])}</li>'
        for point in overview["points"]
    )
    return f'''<section class="chapter overview" id="overview" aria-labelledby="guide-title">
<h1 id="guide-title">{c["nav"][0]}</h1>
<p class="lead">{escape(overview["intro"])}</p><p class="mission">{escape(overview["mission"])}</p>
<p id="capabilities" data-outline class="subheading"><strong>{c["capabilities"]}</strong></p><ul class="capabilities">{capabilities}</ul>
<p class="scope"><strong id="prototype-scope" data-outline>{c["scope"]}</strong> {escape(overview["scope"])}</p></section>'''


def render(lang):
    c = COPY[lang]
    data = json.loads((DOCS / f"guide.{lang}.json").read_text())
    if set(data) != set(SECTIONS):
        raise ValueError(f"{lang}: incomplete section list")
    nav = navigation(c)
    overview = data["overview"]
    sections = [overview_section(overview, c)]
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
        illustration = graphic(c) if key == "workflow" else ""
        sections.append(f'<section class="chapter" id="{key}"><h2>{escape(title)}</h2><p class="intro">{escape(s["intro"])}</p>{illustration}{points}{more}{section_links(key,c,lang)}</section>')
    langnav = "".join(f'<a href="{file}" lang="{k}" hreflang="{k}" data-lang="{k}" aria-label="{label}"'+(' aria-current="true"' if k==lang else '')+f'>{k.upper()}</a>' for k,file,label in [('en','index.html','English'),('fr','fr.html','Français')])
    atlas = "architecture/en.html" if lang == "en" else "architecture/index.html"
    reference_links = f'<a href="{atlas}">{c["diagrams"]}</a><a href="{BLOB}docs/preparation/ENGINEERING-GUIDE.{lang}.md">{c["manual"]}</a>'
    return f'''<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(overview["title"])} · Meetings &amp; Events</title><meta name="description" content="{escape(overview["intro"])}"><link rel="alternate" hreflang="en" href="index.html"><link rel="alternate" hreflang="fr" href="fr.html"><link rel="stylesheet" href="assets/guide.css"><script defer src="assets/guide.js"></script></head><body id="top">
<a class="skip" href="#content">{c["skip"]}</a><header class="site-header"><div class="bar"><a class="brand" href="#top">Meetings &amp; Events</a><div class="head-links"><nav aria-label="{c["controls"]}" class="language">{langnav}</nav><a class="source" href="{REPO}">GitHub <span aria-hidden="true">↗</span></a></div></div><nav class="edition" aria-label="{c["brand"]}"><a href="#overview" aria-current="page">{c["nav"][0]}</a>{reference_links}</nav></header>
<div class="layout"><aside class="rail"><div class="nav-group"><nav aria-label="{c["navtitle"]}">{nav}</nav></div></aside><main id="content">
<details class="mobile-nav"><summary>{c["mobile"]}</summary><nav aria-label="{c["navtitle"]}">{nav}<div class="nav-block"><p>{c["further"]}</p>{reference_links}</div></nav></details>
{''.join(sections)}
<footer><span>{c["foot"]}</span><a href="#top">{c["top"]} ↑</a></footer></main>
<aside class="on-page"><div><p class="toc-name" id="toc-label">{c["toc"]}</p><nav id="toc" aria-labelledby="toc-label"><a href="#capabilities">{c["capabilities"]}</a><a href="#prototype-scope">{c["scope"]}</a></nav></div></aside></div></body></html>
'''

if __name__ == "__main__":
    check = "--check" in sys.argv
    for language, name in (("en", "index.html"), ("fr", "fr.html")):
        path = DOCS / name
        output = render(language)
        if check:
            if not path.is_file() or path.read_text() != output:
                raise SystemExit(f"Regenerate {name} with python scripts/build_guide.py")
        else:
            path.write_text(output)
