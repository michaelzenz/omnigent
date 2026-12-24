import json

from omnigent.entities import ConversationItem, FunctionCallData, FunctionCallOutputData, MessageData
from omnigent.session_assets import asset_matches, extract_session_assets


def _item(
    kind: str, data: MessageData | FunctionCallData | FunctionCallOutputData
) -> ConversationItem:
    return ConversationItem(
        id="item", type=kind, status="completed", response_id="response", created_at=1, data=data
    )


def _message(text: str, *, hidden: bool = False) -> ConversationItem:
    return _item(
        "message",
        MessageData(role="user", content=[{"type": "input_text", "text": text}], is_meta=hidden),
    )


def _call(arguments: str) -> ConversationItem:
    return _item(
        "function_call",
        FunctionCallData(name="read", agent="worker", arguments=arguments, call_id="call"),
    )


def test_recent_references_move_ahead_of_older_assets() -> None:
    items = [
        _message("See [plan](https://Docs.example.org/Plan/?view=edit#heading)."),
        _call(json.dumps({"params": {"issue_key": "APP-142", "flag_name": "project.beta"}})),
        _call(json.dumps({"url": "https://example.org/issues/142?tab=history"})),
    ]
    previous = ["app-142", "https://docs.example.org/Plan", "APP-100"]
    assert extract_session_assets(items, previous) == [
        "https://docs.example.org/Plan",
        "APP-142",
        "project.beta",
        "https://example.org/issues/142",
        "APP-100",
    ]


def test_skip_private_inputs_tool_outputs_and_malformed_references() -> None:
    url = "https://example.org/private"
    items = [
        _message(url, hidden=True),
        _message("https://user:pass@example.org/docs/42 https://example.org/token/value"),
        _message("file:///tmp/notes /tmp/file https://localhost/path"),
        _message("https://example.org/" + "x" * 256),
        _call(json.dumps({"password": url, "resource_key": "/tmp/notes", "command": url})),
        _call('{"url":'),
        _item("function_call_output", FunctionCallOutputData(call_id="call", output=url)),
    ]
    assert extract_session_assets(items) == []


def test_keep_at_most_sixteen_distinct_assets() -> None:
    links = [f"https://example.org/docs/{number}" for number in range(20)]
    assert extract_session_assets([_message(" ".join(links))], ["APP-7"]) == links[:16]


def test_match_complete_identifiers_and_preserve_path_case() -> None:
    assert asset_matches("APP-142", " app-142 ")
    assert not asset_matches("APP-142", "APP-14")
    assert asset_matches("https://example.org/Plan", "https://EXAMPLE.org/Plan/?view=edit")
    assert not asset_matches("https://example.org/Plan", "https://example.org/plan")
    assert not asset_matches("/tmp/file", "/tmp/file")


def test_remove_sensitive_link_details_before_search() -> None:
    from omnigent.session_assets import discovery_text

    assert discovery_text("https://user:pass@example.org/docs/42") == ""
    value = discovery_text("See https://example.org/docs/42?key=abc#id")
    assert value == "See https://example.org/docs/42"
