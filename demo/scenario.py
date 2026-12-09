"""Rehearse a hotel event enquiry through central sales review in a simulated mailbox."""
from argparse import ArgumentParser
from pathlib import Path
from uuid import uuid4

from demo.local_flow import run


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("reports/demo.sqlite"))
    parser.add_argument("--approve", action="store_true", help="Jouer également la décision du commercial.")
    args = parser.parse_args()
    thread = f"seminaire-{uuid4().hex[:12]}"
    print(f"Dossier {thread} · boîte simulée · {args.db}")
    messages = [
        ("Bonjour, nous organisons un séminaire à Lyon le 18 mars 2027 de 09:00 à 12:00. "
         "Nous souhaitons une salle en théâtre avec projection.", "awaiting_details"),
        ("Nous serons 45 participants.", "indicative_sent"),
        ("Pour ce même séminaire, pouvez-vous comparer Lyon et Paris et préparer un devis groupe avant de réserver ?", "awaiting_approval"),
    ]
    for index, (message, expected_status) in enumerate(messages, start=1):
        state = run(args.db, thread, "send", event_id=f"client-{index}", text=message, include_messages=True)
        if state["status"] != expected_status:
            raise RuntimeError(f"Tour {index} : état attendu {expected_status}, observé {state['status']}")
        print(f"Client : {message}")
        if state["pending"]:
            if state["review_team"] != "central" or len(state["mailbox"]) != 2:
                raise RuntimeError("La demande multi-sites doit attendre la revue centrale avant envoi.")
            print(f"Revue commerciale centrale · révision {state['revision']}\nBrouillon : {state['draft']}")
        else:
            print(f"Réponse simulée : {state['mailbox'][-1]['text']}")
    if args.approve:
        approved = run(args.db, thread, "approve", revision=state["revision"],
                       text="Nous préparons une comparaison entre Lyon et Paris pour votre séminaire de 45 personnes le 18 mars. "
                            "Nous reviendrons vers vous avec les disponibilités et les conditions de groupe.")
        if approved["status"] != "approved" or len(approved["mailbox"]) != 3:
            raise RuntimeError("Le message approuvé doit apparaître une seule fois dans la boîte simulée.")
        print(f"Réponse commerciale approuvée : {approved['mailbox'][-1]['text']}")
    else:
        print(f"Pour décider : python -m demo.local_flow --db {args.db} --thread {thread} approve --revision {state['revision']}")


if __name__ == "__main__":
    main()
