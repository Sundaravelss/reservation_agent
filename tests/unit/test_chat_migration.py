import json
import pytest
from scripts.resolve_chat_release import legacy_code


def event(status, code=None):
    return {"LogicalResourceId": "Proxy", "PhysicalResourceId": "accor-meetings-chat-web",
            "ResourceStatus": status, "ResourceProperties": json.dumps({"Code": code or {}})}


def test_only_latest_completed_legacy_code_is_selected():
    recent = {"S3Bucket": "bucket", "S3Key": "chat-web/new"}
    older = {"S3Bucket": "bucket", "S3Key": "chat-web/old"}
    assert legacy_code([event("UPDATE_FAILED"), event("UPDATE_COMPLETE", recent),
                        event("CREATE_COMPLETE", older)], "accor-meetings-chat-web") == ("bucket", "chat-web/new")
    with pytest.raises(RuntimeError):
        legacy_code([event("UPDATE_COMPLETE"), event("CREATE_COMPLETE", older)], "accor-meetings-chat-web")
