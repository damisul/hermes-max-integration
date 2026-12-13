"""Tests for MAX API 2026 hardening (A26-001..004)."""
from __future__ import annotations

import pytest
from max.mixins.base import (
    MaxApiResponseError,
    check_max_json_response,
    truncate_filename,
)


def test_a26_001_check_max_json_response_raises_on_soft_error():
    assert check_max_json_response({"success": True, "message": {"body": {"mid": "m1"}}})["success"] is True
    assert check_max_json_response({"message": {"body": {"mid": "m1"}}}) == {"message": {"body": {"mid": "m1"}}}
    with pytest.raises(MaxApiResponseError) as exc_info:
        check_max_json_response({"success": False, "code": "chat.denied", "message": "Bot kicked"})
    assert exc_info.value.code == "chat.denied"
    assert "Bot kicked" in str(exc_info.value)


@pytest.mark.asyncio
async def test_a26_001_send_treats_http_200_success_false_as_failure(make_adapter, max_api):
    a = make_adapter()
    max_api.route("POST", "/messages", json_body={"success": False, "code": "proto.payload", "message": "bad"})
    result = await a.send("user:42", "hello")
    assert result.success is False


@pytest.mark.asyncio
async def test_a26_002_forwarded_message_prefix_expanded(make_adapter):
    a = make_adapter(extra={"allowed_users": ["42"]})
    update = {
        "update_type": "message_created",
        "message": {
            "sender": {"user_id": 42, "name": "Alice"},
            "recipient": {"chat_type": "dialog", "chat_id": 100, "user_id": 42},
            "body": {"mid": "m-fwd-1", "text": "Summarize this please"},
            "link": {
                "type": "forward",
                "sender": {"name": "Bob"},
                "message": {"body": {"text": "Deploy finishes at 18:00 UTC"}},
            },
        },
    }
    event = await a._on_message_created(update)
    assert event is not None
    assert "[Forwarded from Bob]:\nDeploy finishes at 18:00 UTC" in event.text
    assert event.text.endswith("Summarize this please")


def test_a26_003_truncate_filename_preserves_extension():
    short = "report.pdf"
    assert truncate_filename(short, 200) == short
    long_name = ("a" * 240) + ".tar.gz"
    truncated = truncate_filename(long_name, 200)
    assert len(truncated) == 200
    assert truncated.endswith(".gz")
    long_pdf = ("b" * 220) + ".pdf"
    truncated_pdf = truncate_filename(long_pdf, 200)
    assert len(truncated_pdf) == 200
    assert truncated_pdf.endswith(".pdf")


@pytest.mark.asyncio
async def test_a26_004_disable_link_preview_query_param(make_adapter, max_api):
    a_off = make_adapter()
    await a_off.send("user:42", "See https://example.com")
    assert "disable_link_preview" not in max_api.params(max_api.calls("POST", "/messages")[-1])

    a_on = make_adapter(extra={"disable_link_preview": True})
    await a_on.send("user:42", "See https://example.com")
    assert max_api.params(max_api.calls("POST", "/messages")[-1]).get("disable_link_preview") == "true"

    await a_on.send_buttons("user:42", "Link", [{"type": "callback", "text": "OK", "payload": "ok"}])
    assert max_api.params(max_api.calls("POST", "/messages")[-1]).get("disable_link_preview") == "true"


@pytest.mark.asyncio
async def test_a26_005_edit_treats_http_200_success_false_as_failure(make_adapter, max_api):
    """The finalize edit of a streamed preview must not report a refused PUT as delivered."""
    a = make_adapter()
    a._edit_throttle = 0.0
    max_api.route("PUT", "/messages", json_body={
        "success": False, "code": "proto.payload", "message": "error.edit.empty.result",
    })
    result = await a.edit_message("user:42", "mid-1", "final text")
    assert result.success is False
    assert "error.edit.empty.result" in (result.error or "")
    assert result.retryable is True


@pytest.mark.asyncio
async def test_a26_005_empty_edit_is_not_sent(make_adapter, max_api):
    """An empty edit is refused locally: MAX would answer 200 + error.edit.empty.result."""
    a = make_adapter()
    a._edit_throttle = 0.0
    result = await a.edit_message("user:42", "mid-1", "   \n ")
    assert result.success is False
    assert max_api.calls("PUT", "/messages") == []


@pytest.mark.asyncio
async def test_a26_005_accepted_edit_still_succeeds(make_adapter, max_api):
    a = make_adapter()
    a._edit_throttle = 0.0
    max_api.route("PUT", "/messages", json_body={"success": True})
    result = await a.edit_message("user:42", "mid-1", "final text")
    assert result.success is True
    assert result.message_id == "mid-1"
