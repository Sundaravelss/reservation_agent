"""Exercise the actual durable snapshot/lease contract with a deterministic table."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock

from botocore.exceptions import ClientError
from fastapi import HTTPException
import pytest

from demo.chat_actions import apply
from meetings_agent import case_state, email_delivery


class Table:
    def __init__(self):
        self.items = {}
        self.lock = Lock()

    def get_item(self, *, Key, ConsistentRead):
        assert ConsistentRead
        with self.lock:
            return {"Item": dict(self.items[Key["case_id"]])} if Key["case_id"] in self.items else {}

    def update_item(self, *, Key, UpdateExpression, ConditionExpression, ExpressionAttributeValues, **kwargs):
        with self.lock:
            item = dict(self.items.get(Key["case_id"], Key))
            v = ExpressionAttributeValues
            ok = True
            if UpdateExpression.startswith("SET #lease"):
                owner = v.get(":owner")
                matches = item.get("owner") == owner or (owner is not None and "owner" not in item and "snapshot" not in item and "lease" not in item)
                ok = ("lease" not in item or item["lease_until"] < v[":now"]) and matches
                if ok:
                    item.update(lease=v[":token"], lease_until=v[":expires"])
                    if owner is not None:
                        item["owner"] = owner
            elif UpdateExpression.startswith("SET #snapshot"):
                if ":token" in v:
                    ok = item.get("lease") == v[":token"] and item["lease_until"] >= v[":now"]
                    if ok:
                        item.update(snapshot=v[":snapshot"], lease_until=v[":expires"], version=v[":next"])
                else:
                    owner = v.get(":owner")
                    ownership = item.get("owner") == owner or (owner is not None and "owner" not in item and "snapshot" not in item)
                    ok = "lease" not in item and item.get("version") == v.get(":prior") and ownership
                    if ok:
                        item.update(snapshot=v[":snapshot"], version=v[":next"])
                        if owner is not None:
                            item["owner"] = owner
            elif UpdateExpression.startswith("REMOVE"):
                ok = item.get("lease") == v[":token"]
                if ok:
                    del item["lease"], item["lease_until"]
            else:
                raise AssertionError(UpdateExpression)
            if not ok:
                raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")
            self.items[Key["case_id"]] = item
            return {"Attributes": dict(item)}


@pytest.fixture
def table(monkeypatch):
    monkeypatch.setenv("ACCOR_CASE_TABLE", "test-cases")
    monkeypatch.setenv("ENGINE", "simulation")
    table = Table()
    monkeypatch.setattr(case_state, "_table", lambda: table)
    return table


def test_durable_review_checkpoint_replay_and_owner(table):
    text = "Pouvez-vous accorder une remise ?"
    first = apply("first", "send", event_id="m1", text=text, owner="browser-a")
    assert first["pending"] and first["revision"] == 1
    assert "lease" not in table.items["first"] and table.items["first"]["snapshot"]
    resumed = apply("first", "status", owner="browser-a")
    assert resumed["pending"] and resumed["draft"] == first["draft"]
    replay = apply("first", "send", event_id="m1", text=text, owner="browser-a")
    assert replay["revision"] == 1 and len(replay["messages"]) == 1
    with pytest.raises(HTTPException) as blocked:
        apply("first", "status", owner="browser-b")
    assert blocked.value.status_code == 403
    # An ownerless release or legacy proxy call is not a browser ownership bypass.
    with pytest.raises(HTTPException) as blocked:
        apply("first", "status")
    assert blocked.value.status_code == 403
    with pytest.raises(HTTPException) as blocked:
        apply("first", "send", event_id="m2", text="Other")
    assert blocked.value.status_code == 403
    with pytest.raises(HTTPException) as blocked:
        apply("first", "send", event_id="m1", text="Different text", owner="browser-a")
    assert blocked.value.status_code == 409
    answer = apply("first", "approve", revision=1, text="We will review this.", owner="browser-a")
    assert answer["status"] == "approved"
    assert apply("first", "status", owner="browser-a")["draft"] == "We will review this."


def test_distinct_cases_can_overlap_and_same_case_is_busy(table, tmp_path):
    barrier = Barrier(2, timeout=5)
    path = tmp_path / "unused"
    def write(thread, owner, text):
        with case_state.case_db(thread, path, owner=owner) as (db, persist):
            barrier.wait()
            with pytest.raises(case_state.CaseConflict):
                with case_state.case_db(thread, path, owner=owner):
                    pass
            db.write_bytes(text)
            persist()
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda args: write(*args), [("a", "bob", b"Paris/50"), ("b", "alex", b"Rome/80")]))
    for thread, owner, text in [("a", "bob", b"Paris/50"), ("b", "alex", b"Rome/80")]:
        with case_state.case_db(thread, path, owner=owner, write=False) as (db, _):
            assert db.read_bytes() == text


def test_expired_writer_cannot_overwrite_newer_snapshot(table, tmp_path, monkeypatch):
    now = [1000]
    monkeypatch.setattr(case_state.time, "time", lambda: now[0])
    path = tmp_path / "unused"
    with pytest.raises(case_state.CaseConflict):
        with case_state.case_db("a", path, owner="bob") as (old_db, _):
            old_db.write_bytes(b"old")
            now[0] += case_state.LEASE_SECONDS + 1
            with case_state.case_db("a", path, owner="bob") as (new_db, _):
                new_db.write_bytes(b"new")
    with case_state.case_db("a", path, owner="bob", write=False) as (db, _):
        assert db.read_bytes() == b"new"


def test_confirmed_approval_is_durable_before_external_submission(table, monkeypatch):
    monkeypatch.setattr(email_delivery, "recipients", lambda: ["operator@example.invalid"])
    monkeypatch.setattr(email_delivery, "lookup", lambda *_: None)
    pending = apply("first", "send", event_id="m1", text="Pouvez-vous accorder une remise ?", owner="bob")
    assert pending["pending"]
    sends = []
    def submit(thread, revision, recipient, text):
        # A separate reader can load the already-frozen approval during Graph I/O.
        saved = apply(thread, "status", owner="bob")
        assert saved["status"] == "approved" and saved["draft"] == text
        sends.append((revision, recipient, text))
        return {"status": "accepted_by_graph"}
    monkeypatch.setattr(email_delivery, "submit", submit)
    state = apply("first", "approve", revision=1, text="Approved draft.", recipient="operator@example.invalid",
                  confirm_send=True, owner="bob")
    assert state["email_delivery"]["status"] == "accepted_by_graph" and sends == [(1, "operator@example.invalid", "Approved draft.")]


def test_two_browser_chats_complete_in_reverse_and_retain_own_memory(table, monkeypatch, model_turns):
    import json
    from threading import Event

    monkeypatch.setenv("ENGINE", "concierge")
    overlap = Barrier(2, timeout=5)
    alex_finished = Event()
    completions = []
    bob = ("bob", "Paris", 50, "BOB-CASE")
    alex = ("alex", "Rome", 80, "ALEX-CASE")

    def decide(payload):
        message, history = payload["message"], payload["history"]
        if "CASE" in message:
            name, city, guests, marker = bob if bob[3] in message else alex
            assert not history
            overlap.wait()
            return {"tools": ["search_stays"], "updates": {"service": "stay",
                    "cities": [city], "guests": guests}}
        assert history and "remember" in message
        who = bob if bob[3] in history[0]["content"] else alex
        other = alex if who == bob else bob
        assert who[3] in json.dumps(history) and other[3] not in json.dumps(payload)
        assert payload["brief"]["cities"] == [who[1]]
        assert payload["brief"]["guests"] == who[2]
        return {"intent": "answer"}

    def compose(payload):
        message, history = payload["message"], payload["history"]
        who = bob if bob[3] in message or (history and bob[3] in history[0]["content"]) else alex
        other = alex if who == bob else bob
        assert other[3] not in json.dumps(payload)
        if bob[3] in message:
            assert alex_finished.wait(5)
        assert payload["plan"]["brief"]["cities"] == [who[1]]
        assert payload["plan"]["brief"]["guests"] == who[2]
        return f"I remember {who[2]} guests in {who[1]}."

    model_turns(decide, compose)

    def initial(who):
        name, city, guests, marker = who
        result = apply(name, "send", owner=name,
                       event_id="m1", text=f"Group hotel stay in {city} for {guests} guests. {marker}", language="en")
        completions.append(name)
        if name == "alex":
            alex_finished.set()
        return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_bob = pool.submit(initial, bob)
        first_alex = pool.submit(initial, alex)
        assert first_alex.result(timeout=10)["revision"] == 1
        assert first_bob.result(timeout=10)["revision"] == 1
    assert completions == ["alex", "bob"]
    for who, other in [(bob, alex), (alex, bob)]:
        name, city, guests, marker = who
        fresh = apply(name, "status", owner=name)
        assert marker in json.dumps(fresh) and other[3] not in json.dumps(fresh)
        follow_up = apply(name, "send", owner=name, event_id="m2", text="Do you remember which city and how many guests?",
                          language="en")
        assert follow_up["revision"] == 2 and follow_up["draft"] == f"I remember {guests} guests in {city}."
        assert apply(name, "status", owner=name)["draft"] == follow_up["draft"]
        with pytest.raises(HTTPException) as denied:
            apply(name, "status", owner=other[0])
        assert denied.value.status_code == 403


def test_optional_suggestions_never_hold_case_lease_or_overwrite_new_message(table, monkeypatch, model_turns):
    from threading import Event
    from demo import concierge_model

    monkeypatch.setenv("ENGINE", "concierge")
    started, finish = Event(), Event()
    model_turns(lambda payload: {"tools": ["search_stays"], "updates": {"service": "stay",
                "cities": ["Paris"], "guests": 65 if "65" in payload["message"] else 50}},
                lambda payload: "What dates do you have in mind?" if not payload["history"] else
                "I’ve updated the group size. When would you like to arrive?")
    def suggest(**kwargs):
        started.set()
        assert finish.wait(5)
        return ["Please recommend another hotel"]
    monkeypatch.setattr(concierge_model, "suggest", suggest)
    first = apply("a", "send", owner="bob", event_id="m1", text="Hotel stay in Paris for 50 guests.", language="en")
    assert first["revision"] == 1
    with ThreadPoolExecutor(max_workers=2) as pool:
        background = pool.submit(apply, "a", "suggestions", owner="bob", language="en")
        assert started.wait(5)
        assert "lease" not in table.items["a"]
        send = pool.submit(apply, "a", "send", owner="bob", event_id="m2", text="Hotel stay in Paris for 65 guests.", language="en")
        try:
            saved = send.result(timeout=5)
            assert saved["revision"] == 2
        finally:
            finish.set()
        with pytest.raises(HTTPException) as stale:
            background.result(timeout=5)
        assert stale.value.status_code == 409
    latest = apply("a", "status", owner="bob")
    assert latest["revision"] == 2
    assert latest["suggestions"] == []
    refreshed = apply("a", "suggestions", owner="bob", language="en")
    assert refreshed["revision"] == 2 and refreshed["suggestions"] == ["Please recommend another hotel"]
    assert apply("a", "status", owner="bob")["suggestions"] == refreshed["suggestions"]


def test_provider_exhaustion_preserves_saved_case_and_event_replays_once(table, monkeypatch, model_turns):
    monkeypatch.setenv("ENGINE", "concierge")
    seen = []
    offline = False

    def decide(payload):
        seen.append((payload["message"], payload["brief"]))
        if offline:
            raise OSError("Temporary provider failure")
        if not payload["brief"]:
            return {"tools": ["discover_hotels"], "updates": {"cities": ["Nice"]}}
        return {"intent": "acknowledge"}

    model_turns(decide, lambda payload: "I can help with your Nice enquiry.")
    first = apply("retry", "send", owner="bob", event_id="first", text="Hotels in Nice")
    offline = True
    args = {"owner": "bob", "event_id": "again", "text": "Yeah"}
    with pytest.raises(HTTPException) as unavailable:
        apply("retry", "send", **args)
    assert unavailable.value.status_code == 503
    saved = apply("retry", "status", owner="bob")
    assert saved["messages"] == first["messages"] and saved["mailbox"] == first["mailbox"]
    assert saved["revision"] == first["revision"] and not saved["pending"]
    offline = False
    recovered = apply("retry", "send", **args)
    assert recovered["revision"] == 2 and len(recovered["messages"]) == 2 and not recovered["pending"]
    assert seen[-1] == ("Yeah", {"cities": ["Nice"]})
    assert apply("retry", "send", **args)["mailbox"] == recovered["mailbox"]
    assert len(seen) == 3


def test_explicit_preferences_follow_owner_across_threads_and_can_be_forgotten(table, monkeypatch, model_turns):
    monkeypatch.setenv("ENGINE", "concierge")
    seen = {}

    def decide(payload):
        message = payload["message"]
        seen[message] = payload["preferences"]
        if message == "Remember theatre seating" or message == "Forget the layout preference":
            return {"intent": "answer", "preference_updates": [{
                "field": "layout", "value": "theatre" if message.startswith("Remember") else None,
                "evidence": message}]}
        return {"intent": "answer"}

    model_turns(decide, lambda payload: "How can I help with this event?")
    def send(thread, owner, text):
        return apply(thread, "send", owner=owner, event_id="m1", text=text)

    remember = "Remember theatre seating"
    send("first", "bob", remember)
    send("second", "bob", "New event")
    send("other", "alex", "Separate enquiry")
    send("forget", "bob", "Forget the layout preference")
    send("first", "bob", remember)  # Delayed redelivery cannot resurrect an older preference.
    send("after", "bob", "Check my preferences")
    assert seen == {remember: {}, "New event": {"layout": "theatre"}, "Separate enquiry": {},
                    "Forget the layout preference": {"layout": "theatre"}, "Check my preferences": {}}
