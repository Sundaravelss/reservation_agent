"""Import the official public hotel sitemap into the separate property index.

Usage: python scripts/import_accor_property_index.py path/to/sitemap-fh.en.xml
"""
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SOURCE = "https://all.accor.com/sitemap-fh.en.xml"
DEST = Path(__file__).resolve().parents[1] / "src/meetings_agent/data/accor_property_index.json"


def parse(path):
    properties = {}
    for node in ET.parse(path).getroot().findall("{*}url"):
        url = node.findtext("{*}loc")
        match = re.fullmatch(r"https://all\.accor\.com/hotel/([A-Za-z0-9]+)/index\.en\.shtml", url or "")
        if match:
            properties[match[1]] = node.findtext("{*}lastmod")
    if not properties:
        raise ValueError("No official hotel URLs in the sitemap")
    return {"source": SOURCE, "properties": dict(sorted(properties.items()))}


if __name__ == "__main__":
    directory = parse(sys.argv[1])
    DEST.write_text(json.dumps(directory, indent=2) + "\n")
    print(f"Indexed {len(directory['properties'])} official property IDs")
