from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence
from itertools import chain, islice

from omnigent.entities import ConversationItem, FunctionCallData, MessageData
from omnigent.process_logging import redact_log_text

_MAX_ASSETS = 16
_MAX_ASSET_LENGTH = 256
_MAX_INPUT_LENGTH = 16_384
_LINK = re.compile(r"""\bhttps?://[^\s<>"'`|)\]}]+""", re.IGNORECASE)
_WEB_RESOURCE = re.compile(
    r"(https?://(?:[a-z0-9-]+\.)+[a-z]{2,})(/[a-z0-9._~/-]+)", re.IGNORECASE | re.ASCII
)
_PRIVATE_PATH = re.compile(
    r"/(?:auth|credentials?|hooks?|invite|login|password|reset|secrets?|tokens?|webhooks?)(?:/|$)",
    re.IGNORECASE,
)
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_RESOURCE_FIELDS = {
    "document_id",
    "flag",
    "flag_name",
    "issue_id",
    "issue_key",
    "resource_id",
    "resource_key",
    "source_key",
    "ticket",
    "ticket_id",
    "ticket_key",
}
_LINK_FIELDS = {"url", "link", "uri", "source_url", "resource_url", "document_url"}


def _normalize(value: str) -> str | None:
    if not value or len(value) > _MAX_INPUT_LENGTH:
        return None
    value = value.strip()
    if "://" in value:
        value = value.partition("?")[0].partition("#")[0].rstrip("/")
    if len(value) > _MAX_ASSET_LENGTH or redact_log_text(value) != value:
        return None
    if _IDENTIFIER.fullmatch(value):
        return value
    match = _WEB_RESOURCE.fullmatch(value)
    if not match or _PRIVATE_PATH.search(match[2]) or ".." in match[2].split("/"):
        return None
    return match[1].lower() + match[2]


def discovery_text(text: str) -> str:
    without_parameters = _LINK.sub(lambda match: _normalize(match[0]) or "", text)
    return redact_log_text(without_parameters, include_whitespace_credentials=True).strip()


def _tool_references(arguments: str) -> Iterator[str]:
    if len(arguments) > _MAX_INPUT_LENGTH:
        return
    try:
        values = json.loads(arguments)
    except (ValueError, RecursionError):
        return
    if not isinstance(values, dict):
        return
    for group in (values, values.get("params"), values.get("arguments")):
        if not isinstance(group, dict):
            continue
        for name, value in group.items():
            if not isinstance(value, str):
                continue
            if name in _RESOURCE_FIELDS and _IDENTIFIER.fullmatch(value):
                yield value
            elif name in _LINK_FIELDS and _LINK.fullmatch(value):
                yield value


def _references(items: Sequence[ConversationItem]) -> Iterator[str]:
    for item in items[:64]:
        data = item.data
        if isinstance(data, FunctionCallData):
            yield from _tool_references(data.arguments)
        elif isinstance(data, MessageData) and not data.is_meta:
            for block in data.content[:32]:
                text = block.get("text")
                if block.get("type") not in ("input_text", "output_text", "text"):
                    continue
                if not isinstance(text, str):
                    continue
                for match in _LINK.finditer(text, 0, _MAX_INPUT_LENGTH):
                    if match.end() < _MAX_INPUT_LENGTH or match.end() == len(text):
                        yield match[0].rstrip(".,:;!")


def _asset_key(asset: str) -> str:
    return asset if "://" in asset else asset.lower()


def extract_session_assets(
    items: Sequence[ConversationItem], previous: Sequence[str] = ()
) -> list[str]:
    """Keep distinct resource references from the newest items first."""
    assets: dict[str, str] = {}
    for value in chain(islice(_references(items), 128), previous[:_MAX_ASSETS]):
        asset = _normalize(value)
        if asset:
            assets.setdefault(_asset_key(asset), asset)
            if len(assets) == _MAX_ASSETS:
                break
    return list(assets.values())


def asset_matches(asset: str, query: str) -> bool:
    """Match a complete resource identifier or link. Preserve the case of URL paths."""
    left, right = _normalize(asset), _normalize(query)
    if not left or not right:
        return False
    return _asset_key(left) == _asset_key(right)
