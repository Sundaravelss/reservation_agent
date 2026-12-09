"""Review a curated synthetic trace; optionally attach local commercial feedback."""
import argparse
import json
from functools import partial
from pathlib import Path
import sqlite3

from meetings_agent.config import DEFAULT_ANTHROPIC_MODEL
from meetings_agent.reviewer import build_reviewer, propose_anthropic, propose_bedrock, propose_offline


def main():
    traces = json.loads(Path(__file__).with_name("review_cases.json").read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, choices=[t["id"] for t in traces])
    parser.add_argument("--feedback-db", type=Path, help="Local SQLite store for synthetic feedback")
    parser.add_argument("--feedback", choices=["wrong_language", "wrong_room", "missed_handoff", "helpful"])
    provider = parser.add_mutually_exclusive_group()
    provider.add_argument("--anthropic-model", nargs="?", const=DEFAULT_ANTHROPIC_MODEL,
                          help=f"Use direct Claude for review (default: {DEFAULT_ANTHROPIC_MODEL})")
    provider.add_argument("--bedrock-model", help="Opt in to reviewing the selected synthetic case with Bedrock")
    args = parser.parse_args()
    trace = next(t for t in traces if t["id"] == args.case)
    if args.feedback and not args.feedback_db:
        parser.error("--feedback requires --feedback-db")
    if args.feedback_db:
        with sqlite3.connect(args.feedback_db) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS feedback "
                         "(id INTEGER PRIMARY KEY, trace_id TEXT, release TEXT, reason TEXT, "
                         "created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
            if args.feedback:
                conn.execute("INSERT INTO feedback(trace_id, release, reason) VALUES (?,?,?)",
                             (trace["id"], trace["release"], args.feedback))
            rows = conn.execute("SELECT id,reason FROM feedback WHERE trace_id=? AND release=? ORDER BY id",
                                (trace["id"], trace["release"]))
            trace["feedback"].extend({"id": f"local-{i}", "reason": reason} for i, reason in rows)
    proposer = propose_offline
    if args.bedrock_model:
        proposer = partial(propose_bedrock, args.bedrock_model)
    elif args.anthropic_model:
        proposer = partial(propose_anthropic, args.anthropic_model)
    result = build_reviewer(proposer).invoke({"trace": trace})
    print(json.dumps({"case": args.case, "feedback": trace["feedback"], "findings": result["findings"],
                      "proposal": result["proposal"]}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
