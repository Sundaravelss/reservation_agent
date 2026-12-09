"""Public Accor property identifiers, separate from simulated availability."""
import json
import re
from importlib.resources import files

DIRECTORY = json.loads(files("meetings_agent").joinpath("data/accor_property_index.json").read_text())
WORLD_DIRECTORY = "https://all.accor.com/a/en/destination/world/hotels.html"


def find_property(text):
    match = re.search(r"all\.accor\.com/hotel/([A-Za-z0-9]+)/|\b(?:hotel|hôtel|property)\s+(?:id|code)\s*[:#]?\s*([A-Za-z0-9]+)\b", text, re.I)
    if not match:
        return None
    code = (match[1] or match[2]).upper()
    if code not in DIRECTORY["properties"]:
        return None
    return {"id": code, "url": f"https://all.accor.com/hotel/{code}/index.en.shtml",
            "source": DIRECTORY["source"], "availability": "unknown"}
