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


def test_chat_release_requires_published_guardrail_configuration():
    from scripts import release_chat
    env = {"ACCOR_GUARDRAIL_REQUIRED": "1", "ACCOR_GUARDRAIL_ID": "moderation",
           "ACCOR_GUARDRAIL_VERSION": "1", "ACCOR_GROUNDING_REQUIRED": "1",
           "ACCOR_GROUNDING_GUARDRAIL_ID": "grounding", "ACCOR_GROUNDING_GUARDRAIL_VERSION": "2"}
    release_chat.validate_environment(env)
    for key in env:
        with pytest.raises(ValueError):
            release_chat.validate_environment({k:v for k,v in env.items() if k != key})
    with pytest.raises(ValueError):
        release_chat.validate_environment(dict(env, ACCOR_GROUNDING_GUARDRAIL_VERSION="DRAFT"))


def test_chat_release_smoke_uses_gateway_and_checks_safety(monkeypatch):
    import io
    import json
    from scripts import release_chat

    gateway = "https://gateway-fixture.gateway.bedrock-agentcore.eu-north-1.amazonaws.com/AccorConcierge"
    monkeypatch.setenv("ACCOR_GATEWAY_ENDPOINT", gateway)
    states = [
        {"engine":"concierge", "messages":[], "guardrails":{"enabled":True,"required":True},
         "grounding":{"grounding_configured":True,"grounding_required":True}},
        {"mode":"model","status":"indicative_sent","pending":False,"moderation_status":"allowed"},
    ]
    client = Mock()
    client.invoke_agent_runtime.side_effect = [
        {"statusCode":200,"response":io.BytesIO(json.dumps(state).encode())} for state in states]
    factory = Mock(return_value=client)
    monkeypatch.setattr(release_chat.boto3, "client", factory)
    release_chat.verify("arn:fixture", "DEFAULT")
    assert factory.call_args.kwargs["endpoint_url"] == gateway
    calls = client.invoke_agent_runtime.call_args_list
    assert len(calls) == 2
    assert calls[0].kwargs["runtimeSessionId"] == calls[1].kwargs["runtimeSessionId"]
    assert [json.loads(c.kwargs["payload"])["action"] for c in calls] == ["status","send"]


def test_chat_release_rejects_non_aws_gateway_endpoint(monkeypatch):
    from scripts import release_chat
    monkeypatch.setenv("ACCOR_GATEWAY_ENDPOINT", "https://example.invalid/AccorConcierge")
    factory = Mock()
    monkeypatch.setattr(release_chat.boto3, "client", factory)
    with pytest.raises(ValueError, match="Invalid AgentCore Gateway"):
        release_chat.verify("arn:fixture", "DEFAULT")
    factory.assert_not_called()


def test_runtime_image_artifact_requires_digest():
    uri = "123456789012.dkr.ecr.eu-north-1.amazonaws.com/accor-meetings-runtime@sha256:" + "a" * 64
    assert release.image_artifact(uri) == {"containerConfiguration": {"containerUri": uri}}
    for mutable in (uri.split("@")[0] + ":latest", uri.replace("accor-meetings-runtime", "other"), uri[:-1]):
        with pytest.raises(ValueError, match="immutable"):
            release.image_artifact(mutable)


def test_chat_failed_image_smoke_restores_previous_zip(monkeypatch, tmp_path):
    from scripts import release_chat

    monkeypatch.chdir(tmp_path)
    uri = "123456789012.dkr.ecr.eu-north-1.amazonaws.com/accor-meetings-runtime@sha256:" + "a" * 64
    runtime_id = "accor_meetings_chat_image-test"
    prior = {
        "status": "READY", "agentRuntimeArn": "arn:fixture", "agentRuntimeId": runtime_id,
        "agentRuntimeVersion": "1", "agentRuntimeArtifact": {"codeConfiguration": {"code": {"s3": {
            "bucket": "existing", "prefix": "legacy.zip", "versionId": "version"
        }}}},
        "environmentVariables": {"ANTHROPIC_SECRET_ARN": "arn:secret", "ENGINE": "concierge",
            "ENABLE_CASE_SIMULATOR": "0", "ACCOR_GUARDRAIL_REQUIRED": "1", "ACCOR_GUARDRAIL_ID": "moderation",
            "ACCOR_GUARDRAIL_VERSION": "1", "ACCOR_GROUNDING_REQUIRED": "1",
            "ACCOR_GROUNDING_GUARDRAIL_ID": "grounding", "ACCOR_GROUNDING_GUARDRAIL_VERSION": "2"},
    }
    current = dict(prior)
    control = Mock()
    control.meta.service_model.operation_model.return_value.input_shape.members = {
        key: None for key in ("agentRuntimeId", "agentRuntimeArtifact", "environmentVariables")
    }

    def update(**config):
        current.update(config, agentRuntimeVersion=str(int(current["agentRuntimeVersion"]) + 1))
        return current.copy()

    control.get_agent_runtime.side_effect = lambda **kwargs: current.copy()
    control.get_agent_runtime_endpoint.side_effect = lambda **kwargs: {
        "status": "READY", "liveVersion": current["agentRuntimeVersion"]
    }
    control.update_agent_runtime.side_effect = update
    monkeypatch.setattr(release_chat.boto3, "client", lambda *args, **kwargs: control)
    monkeypatch.setattr(release_chat, "verify", Mock(side_effect=RuntimeError("Smoke failed")))
    with pytest.raises(RuntimeError, match="Smoke failed"):
        release_chat.publish(runtime_id, uri)
    calls = control.update_agent_runtime.call_args_list
    assert calls[0].kwargs["agentRuntimeArtifact"] == release.image_artifact(uri)
    assert calls[1].kwargs["agentRuntimeArtifact"] == prior["agentRuntimeArtifact"]
    assert current["environmentVariables"] == prior["environmentVariables"]
    assert current["agentRuntimeVersion"] == "3"


def test_image_lambda_preserves_distinct_package_and_single_queue_consumer():
    from pathlib import Path
    import yaml

    class CloudFormationLoader(yaml.SafeLoader):
        pass

    def intrinsic(loader, tag, node):
        construct = loader.construct_sequence if isinstance(node, yaml.SequenceNode) else loader.construct_scalar
        return {tag: construct(node)}

    CloudFormationLoader.add_multi_constructor("!", intrinsic)
    template = yaml.load(Path("infra/chat-web/template.yaml").read_text(), Loader=CloudFormationLoader)
    resources = template["Resources"]
    proxy, image = (resources[name]["Properties"] for name in ("Proxy", "ImageProxy"))
    assert proxy["FunctionName"] != image["FunctionName"]
    assert image["PackageType"] == "Image" and "Runtime" not in image and "Handler" not in image
    assert image["Code"]["ImageUri"] == {"Ref": "WebImageUri"}
    assert image["Environment"]["Variables"]["SESSION_SECRET"] == {"Ref": "SessionSigningKey"}
    consumers = [resource for resource in resources.values() if resource["Type"] == "AWS::Lambda::EventSourceMapping"]
    assert len(consumers) == 1
    assert consumers[0]["Properties"]["FunctionName"] == {"If": ["ImageConsumer", {"Ref": "ImageProxy"}, {"Ref": "Proxy"}]}
