"""One local meetings case with typed state, real inventory and a commercial interrupt."""
from datetime import date, datetime
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from demo import agent
from meetings_agent.availability_graph import build_availability_graph
from meetings_agent.language import ambiguous_numeric_date
from meetings_agent.policy import decide

AUTH = dict(active=True, current_revision=True, automation_enabled=True, recipient_ok=True)
MONTHS = (
    "janvier january", "février february", "mars march", "avril april", "mai may",
    "juin june", "juillet july", "août august", "septembre september", "octobre october",
    "novembre november", "décembre december",
)
MONTH_NUM = {word: i for i, names in enumerate(MONTHS, 1) for word in names.split()}
MONTH_PATTERN = "|".join(MONTH_NUM)
RISK = re.compile(r"réserv|\bbook(?:ing)?\b|\breserv|remise|discount|négoci|negotiat|devis|quote|confirm|prix|price|tarif|acompte|deposit|annul|cancel|bloqu|\bblocage\b|\boption\b|\bblock\b|\bhold\b", re.I)


# Accept short standalone answers to qualification questions; unknown vocabulary
# in an out-of-scope turn goes to review instead of reusing a previous result.
FRAGMENT_WORDS = set("""
bonjour hello thanks thank you merci reply in english french réponds répondre répondez en anglais français oui yes pour for nous serons sommes il y aura à au de du la le les
en finalement plutôt correction corrigez rectification instead actually
please change to now it will be we are expect expecting total personnes personne participant participants
invités invité attendees attendee guests guest people pax on from until between and at the sur avec with
horaires heures heure h noon midi théâtre theatre theater classroom classe disposition layout u shape shaped
projection projector visio video conferencing lyon paris lille nice bordeaux ou et mars le prochain next
""".split()) | set(MONTH_NUM)


def is_fact_fragment(text, changes):
    words = re.findall(r"[^\W\d_]+", text.casefold())
    return bool(changes and len(words) <= 35 and set(words) <= FRAGMENT_WORDS)


class Case(TypedDict, total=False):
    event: dict
    revision: int
    language: str
    facts: dict
    availability: dict
    status: str
    draft: str
    kind: str
    unresolved_review: bool


def normalize(text, extracted, old):
    """Merge explicit supported facts. An omitted or unparseable date cannot reuse an old date."""
    facts = old.copy()
    if extracted.get("ville"):
        facts["ville"] = extracted["ville"]
    city = re.search(r"\b(Lyon|Paris|Lille|Nice|Bordeaux)\b", text, re.I)
    if city and not extracted.get("ville"):
        facts["ville"] = city[0].title()
    size = re.search(r"\b(\d+)\s+(?:personnes?|participants?|invités?|people|attendees?|guests?)\b", text, re.I)
    if size:
        facts["effectif"] = int(size[1])
    raw = re.search(r"\b\d{1,2}([/.-])\d{1,2}\1(?:\d{4}|\d{2})\b", text)
    iso = re.search(r"\b\d{4}-\d{2}-\d{2}\b", text)
    dm = re.search(rf"\b(\d{{1,2}})\s+({MONTH_PATTERN})\s+(\d{{4}})\b", text, re.I)
    md = re.search(rf"\b({MONTH_PATTERN})\s+(\d{{1,2}})(?:st|nd|rd|th)?[,]?\s+(\d{{4}})\b", text, re.I)
    if raw or iso or dm or md or extracted.get("date") or re.search(rf"\b({MONTH_PATTERN})\b", text, re.I):
        facts.pop("date", None)
        try:
            if iso:
                facts["date"] = date.fromisoformat(iso[0]).isoformat()
            elif dm or md:
                m = dm or md
                day, month = (m[1], m[2]) if dm else (m[2], m[1])
                facts["date"] = date(int(m[3]), MONTH_NUM[month.lower()], int(day)).isoformat()
            elif raw and not ambiguous_numeric_date(raw[0]):
                a, b, year = map(int, re.split(r"[/.-]", raw[0]))
                month, day = (b, a) if a > 12 else (a, b)
                facts["date"] = date(year, month, day).isoformat()
        except ValueError:
            pass
    time_text = re.sub(r"\b(midi|noon)\b", "12:00", text, flags=re.I)
    times = re.findall(r"\b(\d{1,2})(?::([0-5]\d)|\s*h\s*([0-5]\d)?)(?!\d)", time_text, re.I)
    if times:
        facts.pop("debut", None)
        facts.pop("fin", None)
        if len(times) == 2:
            slots = [f"{int(h):02d}:{a or b or '00'}" for h, a, b in times]
            if slots[0] < slots[1] < "24:00":
                facts["debut"], facts["fin"] = slots
    layout = re.search(r"\b(th[ée][aâ]tre|theater|classroom|classe|en u|u-shape[d]?)\b", text, re.I)
    if layout:
        key = layout[0].lower()
        facts["disposition"] = "classe" if key.startswith("class") else "u" if "u" in key else "theatre"
    for word, tag in (("projection|projector", "projection"), ("visio|video conferencing", "visio")):
        if re.search(word, text, re.I):
            facts["equipements"] = sorted(set(facts.get("equipements", [])) | {tag})
    return facts


def build_case(saver, deliver):
    def qualify(s):
        event, text = s["event"], s["event"]["text"]
        extracted = agent.handle({"message": text})["facts"]
        interpreted = normalize(text, extracted, s.get("facts", {}))
        english = re.search(r"\b(meeting|seminar|attendees|conference room|please|participants for|hello)\b", text, re.I)
        # A new turn must establish its own relation to the case. Inherited facts
        # can complete a valid fragment but cannot turn unrelated mail into a lookup.
        updates = normalize(text, extracted, {})
        changes = any(s.get("facts", {}).get(k) != v for k, v in updates.items())
        domain = re.search(r"\b(séminaire|réunion|conférence|événement|congrès|salle|meeting|seminar|conference|event)\b", text, re.I)
        clarification_fragment = is_fact_fragment(text, changes)
        off_topic = extracted["hors_sujet"] and not domain and not clarification_fragment
        lang = event["language"] or s.get("language") or ("en" if english else "fr")
        if re.search(r"reply in english|répond(?:re|ez) en anglais", text, re.I):
            lang = "en"
        elif re.search(r"reply in french|répond(?:re|ez) en français", text, re.I):
            lang = "fr"
        return {"facts": interpreted, "revision": event["revision"], "language": lang,
                "availability": {}, "kind": "", "draft": "",
                "status": "needs_review" if (s.get("unresolved_review") or extracted["multi"] or RISK.search(text)
                      or interpreted.get("effectif") == 0
                      or off_topic) else "qualified"}

    def assess(s):
        lang, facts = s["language"], s["facts"]
        now = datetime.fromisoformat(s["event"]["at"])
        if s["status"] == "qualified":
            missing = [k for k in ("ville", "date", "effectif", "disposition") if not facts.get(k)]
            if not (facts.get("debut") and facts.get("fin")):
                missing.append("horaires")
            if missing:
                if "ville" in missing:
                    draft = ("Hello, which city are you considering?" if lang == "en"
                             else "Bonjour, dans quelle ville souhaitez-vous organiser cet événement ?")
                else:
                    draft = decide("clarifier", **AUTH, language={"explicit": lang}, missing=missing)["text"]
                return {"status": "awaiting_details", "kind": "clarification", "draft": draft}
            graph = build_availability_graph(allowed_hotels=["LY1", "LY2", "PA1", "LI1"], clock=lambda: now,
                                             authorization=AUTH | {"language": {"explicit": lang}})
            result = graph.invoke({"request": {"query": facts, "action": "disponibilite"}})
            if result["outcome"]["decision"] == "automatique":
                return {"status": "indicative_sent", "availability": result["availability"],
                        "kind": "availability", "draft": result["outcome"]["text"]}
            availability = result["availability"]
        else:
            availability = {}
        draft = ("Our sales team will review your request. No booking or price has been confirmed."
                 if lang == "en" else "Notre équipe commerciale étudiera votre demande. "
                 "Le tarif et la réservation restent à confirmer.")
        return {"status": "awaiting_approval", "kind": "approved", "draft": draft,
                "availability": availability}

    def review(s):
        response = interrupt({"revision": s["revision"], "draft": s["draft"], "kind": "commercial_review"})
        if response["action"] == "send":
            return {"event": response["event"], "status": "new_message", "unresolved_review": True}
        if response["revision"] != s["revision"]:
            raise ValueError("La révision commerciale a changé.")
        if response["action"] == "approve":
            return {"status": "approved", "draft": response.get("text") or s["draft"], "unresolved_review": False}
        return {"status": "refused", "unresolved_review": False}

    def dispatch(s):
        deliver(s["revision"], s["kind"], s["draft"])
        return {}

    g = StateGraph(Case)
    for name, fn in (("qualify", qualify), ("assess", assess), ("review", review), ("dispatch", dispatch)):
        g.add_node(name, fn)
    g.add_edge(START, "qualify")
    g.add_edge("qualify", "assess")
    g.add_conditional_edges("assess", lambda s: "review" if s["status"] == "awaiting_approval" else "dispatch",
                            ["review", "dispatch"])
    g.add_conditional_edges("review", lambda s: {"new_message": "qualify", "approved": "dispatch",
                                                 "refused": END}[s["status"]], ["qualify", "dispatch", END])
    g.add_edge("dispatch", END)
    return g.compile(checkpointer=saver)
