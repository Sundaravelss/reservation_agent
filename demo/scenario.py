"""Rehearse the synthetic Lyon enquiry, stopping before a commercial commitment."""
from argparse import ArgumentParser
from pathlib import Path
from uuid import uuid4

from demo.local_flow import run


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("reports/demo.sqlite"))
    args = parser.parse_args()
    thread = f"lyon-{uuid4().hex[:12]}"
    print(f"Dossier {thread} · boîte simulée · {args.db}")
    messages = [
        ("Séminaire à Lyon le 18 mars 2027 de 09:00 à 12:00 en théâtre avec projection.", "awaiting_details"),
        ("Pour 45 personnes.", "indicative_sent"),
        ("Pouvez-vous réserver et accorder une remise ?", "awaiting_approval"),
    ]
    for index, (message, expected_status) in enumerate(messages, start=1):
        state = run(args.db, thread, "send", event_id=f"client-{index}", text=message)
        if state["status"] != expected_status:
            raise RuntimeError(f"Tour {index} : état attendu {expected_status}, observé {state['status']}")
        print(f"Client : {message}")
        if state["pending"]:
            print(f"Validation du commercial requise · révision {state['revision']}")
            print(f"Brouillon : {state['draft']}")
        else:
            print(f"Réponse simulée : {state['mailbox'][-1]['text']}")
    print(f"Pour décider : ouvrez ce dossier dans l’interface locale, ou utilisez "
          f"python -m demo.local_flow --db {args.db} --thread {thread} approve --revision {state['revision']}")


if __name__ == "__main__":
    main()
