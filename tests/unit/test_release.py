from unittest.mock import Mock, call

import pytest

from scripts import release_runtime as release


@pytest.fixture
def prepared(monkeypatch):
    for key, value in {"CANDIDATE_VERSION": "4", "PREVIOUS_VERSION": "3",
                       "CANDIDATE_ARN": "arn:demo"}.items():
        monkeypatch.setenv(key, value)
    control = Mock()
    endpoint_state = {"STAGING": "4", "LIVE": "3"}

    def get(**args):
        return {"status": "READY", "agentRuntimeArn": "arn:demo",
                "liveVersion": endpoint_state[args["endpointName"]]}

    def update(**args):
        endpoint_state[args["endpointName"]] = args["agentRuntimeVersion"]

    control.get_agent_runtime_endpoint.side_effect = get
    control.update_agent_runtime_endpoint.side_effect = update
    return control, endpoint_state


def test_failed_smoke_restores_prior_version(prepared, monkeypatch):
    control, state = prepared
    smoke = Mock(side_effect=[RuntimeError("Candidate failed"), None])
    monkeypatch.setattr(release, "smoke", smoke)
    monkeypatch.setenv("CANDIDATE_ENGINE", "anthropic")
    with pytest.raises(RuntimeError, match="Candidate failed"):
        release.promote(control, "runtime")
    assert state["LIVE"] == "3"
    assert smoke.call_args_list == [call("arn:demo", "LIVE", "anthropic"), call("arn:demo", "LIVE")]
    assert [c.kwargs["agentRuntimeVersion"] for c in control.update_agent_runtime_endpoint.call_args_list] == ["4", "3"]


def test_concurrent_live_change_aborts_promotion(prepared):
    control, state = prepared
    state["LIVE"] = "5"
    with pytest.raises(ValueError, match="live endpoint changed"):
        release.promote(control, "runtime")
    control.update_agent_runtime_endpoint.assert_not_called()


def test_direct_claude_deployment_references_secret(monkeypatch):
    monkeypatch.setenv("ENGINE", "anthropic")
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-key")
    monkeypatch.delenv("ANTHROPIC_SECRET_ARN", raising=False)
    with pytest.raises(ValueError, match="ANTHROPIC_SECRET_ARN"):
        release.model_environment()
    monkeypatch.setenv("ANTHROPIC_SECRET_ARN", "arn:fixture")
    assert release.model_environment() == {
        "ENGINE": "anthropic", "ANTHROPIC_SECRET_ARN": "arn:fixture",
    }


def test_staging_case_smoke_uses_one_session_and_the_real_runtime(monkeypatch, tmp_path):
    import io
    import json
    from fastapi.testclient import TestClient
    from demo.runtime import app

    monkeypatch.setenv("ENABLE_CASE_SIMULATOR", "1")
    monkeypatch.setenv("ENGINE", "simulation")
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "runtime.sqlite"))
    sessions = []
    with TestClient(app) as http:
        def invoke(**kwargs):
            sessions.append(kwargs["runtimeSessionId"])
            response = http.post("/invocations", json=json.loads(kwargs["payload"]))
            return {"statusCode": response.status_code, "response": io.BytesIO(response.content)}

        client = Mock()
        client.invoke_agent_runtime.side_effect = invoke
        monkeypatch.setattr(release.boto3, "client", lambda *args, **kwargs: client)
        release.smoke_case("arn:demo", "STAGING")
    assert len(sessions) == 3 and len(set(sessions)) == 1


def test_failed_flow_smoke_restores_previous_live(prepared, monkeypatch):
    control, state = prepared
    monkeypatch.setenv("FLOW_ARN", "arn:flow")
    monkeypatch.setattr(release, "smoke", Mock())
    monkeypatch.setattr(release, "smoke_flow", Mock(side_effect=RuntimeError("Express failed")))
    with pytest.raises(RuntimeError, match="Express failed"):
        release.promote(control, "runtime")
    assert state["LIVE"] == "3"


def test_failed_express_status_rejects_http_success(monkeypatch):
    from scripts import smoke_flow
    client = Mock()
    client.start_sync_execution.return_value = {"status": "FAILED", "error": "States.Timeout"}
    monkeypatch.setattr(smoke_flow.boto3, "client", lambda *args, **kwargs: client)
    with pytest.raises(RuntimeError, match="States.Timeout"):
        smoke_flow.smoke_flow("arn:flow", "bedrock")
