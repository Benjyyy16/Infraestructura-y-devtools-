import pytest
from soviak.app.application.policy_loader import PolicyParseError, load_policy_document


def test_json_policy_loads() -> None:
    policy = load_policy_document(
        '{"policy_id":"pol-json","version":1,"organization_id":"org-acme",'
        '"allowed_tools":["search"],"allowed_operations":["read"]}',
        "json",
    )
    assert policy.policy_id == "pol-json"


def test_yaml_policy_loads() -> None:
    policy = load_policy_document(
        "policy_id: pol-yaml\nversion: 1\norganization_id: org-acme\n"
        "allowed_tools: [search]\nallowed_operations: [read]\n",
        "yaml",
    )
    assert policy.policy_id == "pol-yaml"


def test_yaml_duplicate_keys_are_rejected() -> None:
    with pytest.raises(PolicyParseError):
        load_policy_document("policy_id: a\npolicy_id: b\n", "yaml")


def test_policy_extra_fields_are_rejected() -> None:
    with pytest.raises(PolicyParseError):
        load_policy_document(
            '{"policy_id":"pol","version":1,"organization_id":"org",'
            '"unexpected":"value"}',
            "json",
        )

