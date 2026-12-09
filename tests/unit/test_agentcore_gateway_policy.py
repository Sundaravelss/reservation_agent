"""Offline checks of the exact staged AWS resources; not a live Cedar evaluation."""
import json
import re
from pathlib import Path

from botocore.session import Session
from botocore.validate import validate_parameters

ROOT = Path(__file__).resolve().parents[2]
CONFIG = json.loads((ROOT / "infra/agentcore-policy/template.json").read_text())
RESOURCES = CONFIG["Resources"]
ACCOUNT = "123456789012"
REGION = "eu-north-1"
RUNTIME = f"arn:aws:bedrock-agentcore:{REGION}:{ACCOUNT}:runtime/accor_meetings_chat_image-abcdefghij"
GATEWAY = f"arn:aws:bedrock-agentcore:{REGION}:{ACCOUNT}:gateway/accor-meetings-chat-policy-abcdefghij"
ENGINE = f"arn:aws:bedrock-agentcore:{REGION}:{ACCOUNT}:policy-engine/AccorChatPolicy-abcdefghij"
ROLE = f"arn:aws:iam::{ACCOUNT}:role/AccorGateway"
TARGET = RESOURCES["RuntimeTarget"]["Properties"]["TargetConfiguration"]["Http"]["AgentcoreRuntime"]
SCHEMA = TARGET["Schema"]["Source"]["InlinePayload"]


def policy(name):
    return RESOURCES[name]["Properties"]["Definition"]["Cedar"]["Statement"]["Fn::Sub"]


def test_gateway_uses_enforcement_and_authenticated_runtime_target():
    gateway = RESOURCES["Gateway"]["Properties"]
    assert gateway["AuthorizerType"] == "AWS_IAM"
    assert gateway["PolicyEngineConfiguration"]["Mode"] == "ENFORCE"
    # The runtime is an HTTP target, not MCP.
    assert "ProtocolType" not in gateway
    assert TARGET["Qualifier"] == "DEFAULT"
    assert RESOURCES["RuntimeTarget"]["Properties"]["CredentialProviderConfigurations"] == [
        {"CredentialProviderType": "GATEWAY_IAM_ROLE"}]
    request = json.loads(SCHEMA)["paths"]["/invocations"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert set(request["required"]) == {"operation", "thread", "action"}
    assert set(request["properties"]) >= {"operation", "thread", "action", "revision", "recipient", "confirm_send"}
    assert re.fullmatch(CONFIG["Parameters"]["RuntimeArn"]["AllowedPattern"], RUNTIME)
    assert not re.fullmatch(CONFIG["Parameters"]["RuntimeArn"]["AllowedPattern"], RUNTIME.replace("_chat", ""))


def test_role_scoped_policies_have_disjoint_privileges_and_no_global_permit():
    expected = {
        "GuestPermit": {"send", "status", "suggestions"},
        "GuestForbidden": {"send", "status", "suggestions"},
        "ReviewerPermit": {"status", "approve", "refuse", "followup"},
        "ReleasePermit": {"status", "send"},
    }
    for name, actions in expected.items():
        statement = policy(name)
        assert set(re.findall(r'context.input.action == "([^"]+)"', statement)) == actions
        assert 'context.input.operation == "web_chat"' in statement
        assert 'action == AgentCore::Action::"AccorConcierge___POST:/invocations"' in statement
        assert 'resource == AgentCore::Gateway::"${Gateway.GatewayArn}"' in statement
        assert statement.startswith("forbid(" if name == "GuestForbidden" else "permit(")
        assert "principal == AgentCore::IamEntity::" in statement
        assert RESOURCES[name]["Properties"]["EnforcementMode"] == "ACTIVE"
        assert RESOURCES[name]["Properties"]["ValidationMode"] == "FAIL_ON_ANY_FINDINGS"
    assert "context.input has revision && context.input.revision > 0" in policy("ReviewerPermit")
    assert "!(context.input has recipient)" in policy("GuestPermit")
    assert "!(context.input has confirm_send)" in policy("GuestPermit")
    assert "context.input has event_id && context.input has text" in policy("GuestPermit")
    assert "context.input has language" in policy("GuestPermit")
    assert "context.input.confirm_send && context.input has recipient && context.input has text" in policy("ReviewerPermit")
    assert 'context.input.action == "followup" && context.input has now' in policy("ReviewerPermit")


def test_locked_runtime_is_opt_in_and_denies_every_other_principal():
    assert CONFIG["Parameters"]["LockRuntime"]["Default"] == "false"
    assert RESOURCES["RuntimeLock"]["Condition"] == "AttachRuntimeLock"
    assert CONFIG["Rules"]["RequireExactGatewayForLock"]
    document = json.loads(RESOURCES["RuntimeLock"]["Properties"]["Policy"]["Fn::Sub"])
    allow, deny = document["Statement"]
    assert allow["Principal"] == {"AWS": "${GatewayRole.Arn}"}
    assert deny["Effect"] == "Deny"
    assert deny["Principal"] == {"AWS": "*"}
    assert deny["Condition"] == {"ArnNotEquals": {"aws:PrincipalArn": "${GatewayRole.Arn}"}}
    assert allow["Resource"] == deny["Resource"] == "${RuntimeArn}"
    trust = RESOURCES["GatewayRole"]["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]
    assert trust["Principal"] == {"Service": "bedrock-agentcore.amazonaws.com"}
    assert trust["Condition"]["StringEquals"]["aws:SourceAccount"] == {"Ref": "AWS::AccountId"}
    assert trust["Condition"]["ArnLike"]["aws:SourceArn"]["Fn::If"][:2] == [
        "ExactGatewayKnown", {"Ref": "TrustedGatewayArn"}]
    assert CONFIG["Rules"]["DistinctReviewers"] and CONFIG["Rules"]["DistinctRelease"]


def test_sdk_shapes_support_http_target_and_policy_configuration():
    # The installed SDK has the documented APIs; validate equivalent concrete
    # arguments locally without calling AWS or provisioning anything.
    model = Session().get_service_model("bedrock-agentcore-control")
    params = {
        "CreateGateway": {
            "name": "accor-meetings-chat-policy", "authorizerType": "AWS_IAM", "roleArn": ROLE,
            "policyEngineConfiguration": {"arn": ENGINE, "mode": "ENFORCE"}
        },
        "CreateGatewayTarget": {
            "gatewayIdentifier": "accor-meetings-chat-policy-abcdefghij", "name": "AccorConcierge",
            "targetConfiguration": {"http": {"agentcoreRuntime": {
                "arn": RUNTIME, "qualifier": "DEFAULT", "schema": {"source": {"inlinePayload": SCHEMA}}
            }}},
            "credentialProviderConfigurations": [{"credentialProviderType": "GATEWAY_IAM_ROLE"}],
        },
        "CreatePolicy": {
            "name": "GuestPermit", "policyEngineId": "AccorChatPolicy-abcdefghij",
            "definition": {"cedar": {"statement": policy("GuestPermit")
                .replace("${AWS::Partition}", "aws").replace("${AWS::AccountId}", ACCOUNT)
                .replace("${GuestRoleName}", "GuestRole").replace("${Gateway.GatewayArn}", GATEWAY)}},
            "validationMode": "FAIL_ON_ANY_FINDINGS", "enforcementMode": "ACTIVE",
        },
        "PutResourcePolicy": {"resourceArn": RUNTIME, "policy":
            RESOURCES["RuntimeLock"]["Properties"]["Policy"]["Fn::Sub"]
            .replace("${RuntimeArn}", RUNTIME).replace("${GatewayRole.Arn}", ROLE)}
    }
    for action, args in params.items():
        validate_parameters(args, model.operation_model(action).input_shape)
