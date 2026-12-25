"""Feishu (Lark) custom-bot webhook channel.

Plain text is sent as ``msg_type=text``; markdown is rendered with a message
card (``msg_type=interactive``) whose body is a markdown element, optionally
with a card header when a title is given.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from typing import Any

from .base import Channel, ChannelError, Message, optional_option, post_json, require_option


def _sign(secret: str, timestamp: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    return base64.b64encode(hmac_code).decode("utf-8")


def _with_sign(payload: dict[str, Any], secret: str | None) -> dict[str, Any]:
    if secret:
        timestamp = str(int(time.time()))
        payload["timestamp"] = timestamp
        payload["sign"] = _sign(secret, timestamp)
    return payload


def build_text_payload(text: str, secret: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "msg_type": "text",
        "content": {"text": text},
    }
    return _with_sign(payload, secret)


def build_card_payload(markdown_content: str, title: str | None = None) -> dict[str, Any]:
    card: dict[str, Any] = {
        "config": {"wide_screen_mode": True},
        "elements": [{"tag": "markdown", "content": markdown_content}],
    }
    if title:
        card["header"] = {
            "title": {"tag": "plain_text", "content": title},
            "template": "blue",
        }
    return {"msg_type": "interactive", "card": card}


class FeishuChannel(Channel):
    type_name = "feishu"

    def __init__(self, options: dict[str, Any]) -> None:
        super().__init__(options)
        self._webhook_url = require_option(self.type_name, options, "webhook_url")
        self._secret = optional_option(self.type_name, options, "webhook_secret")

    def send(self, message: Message) -> None:
        if message.is_markdown:
            payload = build_card_payload(message.text, title=message.title)
        else:
            payload = build_text_payload(message.text)
        _with_sign(payload, self._secret)

        status, body, error = post_json(self._session, self._webhook_url, payload)
        if error:
            raise ChannelError(self.type_name, error)
        # Feishu returns {"code": 0, ...} or legacy {"StatusCode": 0, ...}
        code = body.get("code", body.get("StatusCode", 0))
        if status != 200 or code not in (0, None):
            detail = body.get("msg") or body.get("StatusMessage") or f"HTTP {status}"
            raise ChannelError(self.type_name, f"status={status} code={code} msg={detail}")
