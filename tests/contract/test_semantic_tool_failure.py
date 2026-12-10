from demo.chat_actions import apply
from demo import concierge_tools


def test_partial_catalogue_outage_retains_the_other_result(tmp_path, monkeypatch, model_turns):
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "demo.sqlite"))
    real_lookup = concierge_tools.run_tool
    calls = []

    def lookup(name, *args, **kwargs):
        calls.append(name)
        if name == "search_meetings":
            raise TimeoutError
        return real_lookup(name, *args, **kwargs)

    monkeypatch.setattr(concierge_tools, "run_tool", lookup)
    def write(payload):
        results = payload["current_tool_results"]
        assert results["search_meetings"]["status"] == "unavailable"
        assert results["discover_hotels"]["options"]
        return "I can compare the catalogue properties in Paris. I couldn't check the meeting calendar just now."

    model_turns(lambda _: {"tools": ["search_meetings", "discover_hotels"], "updates": {"cities": ["Paris"]}}, write)
    state = apply("partial", "send", text="Compare hotels and check meeting availability in Paris.", event_id="1")
    assert calls == ["search_meetings"] * 3 + ["discover_hotels"]
    assert state["pending"] is False
    assert len(state["mailbox"]) == 1
