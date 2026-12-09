"""Record an aggregate from a dated judge, billing or business report for later review."""
import argparse
import csv
from datetime import datetime, timezone
import math
from pathlib import Path
import sqlite3

CATALOG = Path(__file__).with_name("metrics_catalog.csv")


def record(db, *, metric, source, cohort, start, end, value, samples, currency=None):
    with CATALOG.open(encoding="utf-8") as file:
        units = {row["metric_id"]: row["unit"] for row in csv.DictReader(file)}
    if metric not in units:
        raise ValueError("Identifiant de métrique inconnu.")
    begin, finish = (datetime.fromisoformat(t) for t in (start, end))
    if begin.utcoffset() is None or finish.utcoffset() is None or begin >= finish:
        raise ValueError("Une fenêtre datée avec fuseau est requise.")
    unit = units[metric]
    if not source.strip() or not cohort.strip() or samples <= 0 or not math.isfinite(value):
        raise ValueError("Source, cohorte, échantillon positif et valeur finie requis.")
    if (unit == "%" and not 0 <= value <= 100) or (unit == "0–1" and not 0 <= value <= 1):
        raise ValueError("Score hors intervalle.")
    if unit.startswith("currency") and not (currency and len(currency) == 3 and currency.isalpha()):
        raise ValueError("Préciser la devise ISO du montant.")
    db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS measurements (
            metric TEXT, source TEXT, cohort TEXT, start TEXT, end TEXT, value REAL,
            samples INTEGER, unit TEXT, currency TEXT, UNIQUE(metric,source,cohort,start,end))""")
        conn.execute("INSERT INTO measurements VALUES (?,?,?,?,?,?,?,?,?)", (
            metric, source, cohort, begin.astimezone(timezone.utc).isoformat(), finish.astimezone(timezone.utc).isoformat(), value, samples, unit,
            currency.upper() if currency else None))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("reports/observability/measurements.sqlite"))
    for name in ("metric","source","cohort","start","end"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--value", type=float, required=True)
    parser.add_argument("--samples", type=int, required=True)
    parser.add_argument("--currency")
    record(**vars(parser.parse_args()))


if __name__ == "__main__":
    main()
