"""DingTalk custom-bot webhook channel."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
import urllib.parse
from typing import Any

from .base import Channel, ChannelError, Message, optional_option, post_json, require_option

_TITLE_FALLBACK_MAX = 50


def _signed_url(webhook_url: str, secret: str, timestamp_ms: int) -> str:
    string_to_sign = f"{timestamp_ms}\n{secret}"
    hmac_code = hmac.new(
        secret.encode("utf-8"), string_to_sign.encode("utf-8"), digestmod=hashlib.sha256
    ).digest()
    sign = base64.b64encode(hmac_code).decode("utf-8")
    separator = "&" if "?" in webhook_url else "?"
    return f"{webhook_url}{separator}timestamp={timestamp_ms}&sign={urllib.parse.quote_plus(sign)}"


def _markdown_title(message: Message) -> str:
    """DingTalk markdown requires a title; fall back to the first text line."""

    if message.title:
        return message.title
    first_line = message.text.strip().splitlines()[0] if message.text.strip() else ""
    return first_line[:_TITLE_FALLBACK_MAX] or "通知"


class DingTalkChannel(Channel):
    type_name = "dingtalk"

    def __init__(self, options: dict[str, Any]) -> None:
        super().__init__(options)
        self._webhook_url = require_option(self.type_name, options, "webhook_url")
        self._secret = optional_option(self.type_name, options, "secret")

    def send(self, message: Message) -> None:
        url = self._webhook_url
        if self._secret:
            url = _signed_url(url, self._secret, int(time.time() * 1000))

        if message.is_markdown:
            payload = {
                "msgtype": "markdown",
                "markdown": {"title": _markdown_title(message), "text": message.text},
            }
        else:
            payload = {"msgtype": "text", "text": {"content": message.text}}

        status, body, error = post_json(self._session, url, payload)
        if error:
            raise ChannelError(self.type_name, error)
        errcode = body.get("errcode")
        if status != 200 or errcode != 0:
            detail = body.get("errmsg") or f"HTTP {status}"
            raise ChannelError(self.type_name, f"status={status} errcode={errcode} msg={detail}")
