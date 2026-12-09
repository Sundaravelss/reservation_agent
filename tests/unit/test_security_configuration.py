"""Offline cross-file deployment contract checks; no AWS credentials or calls."""
import json
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]


class CloudFormationLoader(yaml.SafeLoader):
    pass


def intrinsic(loader, tag, node):
    if isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    elif isinstance(node, yaml.MappingNode):
        value = loader.construct_mapping(node, deep=True)
    else:
        value = loader.construct_scalar(node)
    return {tag if tag == "Ref" else f"Fn::{tag}": value}


CloudFormationLoader.add_multi_constructor("!", intrinsic)


def test_gateway_web_template_uses_exact_gateway_permission_not_direct_access():
    web = yaml.load((ROOT / "infra/chat-web/template.yaml").read_text(), Loader=CloudFormationLoader)
    assert web["Parameters"]["GatewayArn"]["Default"] == ""
    assert web["Parameters"]["GatewayEndpoint"]["Default"] == ""
    assert "GatewayConfiguration" in web["Rules"]
    # CloudFormation Rules' Fn::Equals accepts strings, not Boolean results.
    gateway_empty = {"Fn::Equals": [{"Ref": "GatewayArn"}, ""]}
    endpoint_empty = {"Fn::Equals": [{"Ref": "GatewayEndpoint"}, ""]}
    assert web["Rules"]["GatewayConfiguration"]["Assertions"][0]["Assert"] == {
        "Fn::Or": [
            {"Fn::And": [gateway_empty, endpoint_empty]},
            {"Fn::And": [{"Fn::Not": [gateway_empty]}, {"Fn::Not": [endpoint_empty]}]},
        ]
    }
    resources = web["Resources"]
    statements = resources["Role"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]
    conditional = next(item["Fn::If"] for item in statements if item.get("Fn::If", [None])[0] == "GatewayEnabled")
    assert conditional[1] == {"Effect": "Allow", "Action": "bedrock-agentcore:InvokeGateway", "Resource": {"Ref": "GatewayArn"}}
    assert conditional[2]["Action"] == "bedrock-agentcore:InvokeAgentRuntime"
    assert resources["Proxy"]["Properties"]["Environment"]["Variables"]["ACCOR_GATEWAY_ENDPOINT"] == {"Ref": "GatewayEndpoint"}


def test_gateway_outputs_match_web_and_release_configuration():
    gateway = json.loads((ROOT / "infra/agentcore-policy/template.json").read_text())
    assert {"GatewayArn", "GatewayEndpoint", "GatewayRoleArn"} <= gateway["Outputs"].keys()
    workflow = (ROOT / ".github/workflows/chat.yml").read_text()
    assert 'GatewayArn=$CHAT_GATEWAY_ARN' in workflow
    assert 'GatewayEndpoint=$ACCOR_GATEWAY_ENDPOINT' in workflow
    bootstrap = (ROOT / "infra/bootstrap/chat.tf").read_text()
    assert '"bedrock-agentcore:InvokeGateway"], Resource = [var.chat_gateway_arn]' in bootstrap
