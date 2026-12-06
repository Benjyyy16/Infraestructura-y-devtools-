from __future__ import annotations

import json
from typing import Any, Literal

import yaml
from pydantic import ValidationError

from ..domain.policy import PolicyDocument


class PolicyParseError(ValueError):
    pass


class _UniqueKeyLoader(yaml.SafeLoader):
    pass


def _construct_unique_mapping(
    loader: _UniqueKeyLoader,
    node: yaml.MappingNode,
    deep: bool = False,
) -> dict[Any, Any]:
    result: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise PolicyParseError("duplicate policy key")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def load_policy_document(content: str, fmt: Literal["json", "yaml"]) -> PolicyDocument:
    if not isinstance(content, str) or not content.strip() or len(content.encode()) > 100_000:
        raise PolicyParseError("policy content is empty or too large")
    try:
        raw = json.loads(content) if fmt == "json" else yaml.load(content, Loader=_UniqueKeyLoader)
    except (json.JSONDecodeError, yaml.YAMLError, PolicyParseError) as exc:
        raise PolicyParseError("policy document syntax is invalid") from exc
    if not isinstance(raw, dict):
        raise PolicyParseError("policy document must be an object")
    try:
        return PolicyDocument.model_validate(raw)
    except ValidationError as exc:
        raise PolicyParseError("policy document schema is invalid") from exc

