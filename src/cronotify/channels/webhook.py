"""Generic JSON webhook channel.

Always POSTs ``{"text": <消息>}``; markdown messages additionally carry
``format`` (and ``title`` when set). Any 2xx is considered success.
"""

from __future__ import annotations

from typing import Any

from .base import Channel, ChannelError, Message, post_json, require_option


class WebhookChannel(Channel):
    type_name = "webhook"

    def __init__(self, options: dict[str, Any]) -> None:
        super().__init__(options)
        self._url = require_option(self.type_name, options, "url")

    def send(self, message: Message) -> None:
        payload: dict[str, Any] = {"text": message.text}
        if message.is_markdown:
            payload["format"] = "markdown"
        if message.title:
            payload["title"] = message.title

        status, body, error = post_json(self._session, self._url, payload)
        if error:
            raise ChannelError(self.type_name, error)
        if not 200 <= status < 300:
            detail = body.get("msg") or body.get("message") or f"HTTP {status}"
            raise ChannelError(self.type_name, f"status={status} msg={detail}")
