import json
from unittest.mock import patch

import pytest

from demo import concierge_model as model


@pytest.mark.parametrize("language,history,facts,choices", [
    ("en", [], {}, ["Can you help plan a meeting in Lyon?", "I'd like dinner in Bordeaux."]),
    ("fr", [{"role": "assistant", "content": "Le Bistrot des Quais vous convient-il ?"}],
     {"grounding": "Bistrot des Quais"}, ["Le Bistrot des Quais me plaît.", "Et pour trois personnes ?"]),
])
def test_suggestions_use_conversation_and_catalog(language, history, facts, choices):
    with patch.object(model, "structured_message", return_value={"suggestions": choices}) as provider:
        assert model.suggest(history=history, language=language, facts=facts) == choices
    options = provider.call_args.kwargs
    payload = json.loads(options["message"])
    assert (payload["language"], payload["facts"], payload["history"]) == (language, facts, history)
    assert "Bistrot des Quais" in options["prompt"]
    assert options["schema"]["properties"]["suggestions"]["type"] == "array"


@pytest.mark.parametrize("choices", [["Only one"], ["yes", " YES "], ["ok", None], ["x" * 101, "ok"]])
def test_rejects_malformed_suggestions(choices):
    with patch.object(model, "structured_message", return_value={"suggestions": choices}):
        with pytest.raises(model.ConciergeUnavailable):
            model.suggest(history=[], language="en", facts={})
