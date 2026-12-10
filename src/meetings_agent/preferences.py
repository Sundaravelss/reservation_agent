"""Small opt-in preference profile scoped to the signed browser principal."""
from contextlib import closing
import hashlib
import json
import sqlite3

from .case_state import case_db

PREFIX = "internal:preferences:"


def profile(owner, local_path, *, changes=None, stamp=0):
    key = PREFIX + hashlib.sha256(owner.encode()).hexdigest()
    with case_db(key, local_path, owner=owner, write=bool(changes)) as (path, _):
        if not path.exists() and not changes:
            return {}
        with closing(sqlite3.connect(path)) as db, db:
            if changes:
                db.execute("CREATE TABLE IF NOT EXISTS preferences (field TEXT PRIMARY KEY, value TEXT, stamp INTEGER)")
                for field, value in changes.items():
                    if field in {"language", "layout", "occupancy", "criteria"}:
                        db.execute("""INSERT INTO preferences VALUES (?,?,?)
                                      ON CONFLICT(field) DO UPDATE SET value=excluded.value, stamp=excluded.stamp
                                      WHERE excluded.stamp > preferences.stamp""", (field, json.dumps(value), stamp))
            elif not db.execute("SELECT 1 FROM sqlite_master WHERE name='preferences'").fetchone():
                return {}
            return {field: json.loads(value) for field, value in db.execute(
                "SELECT field,value FROM preferences WHERE value != 'null'")}
