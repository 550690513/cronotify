"""WeCom (WeChat Work) group-bot webhook channel."""

from __future__ import annotations

from typing import Any

from .base import Channel, ChannelError, Message, post_json, require_option


class WeComChannel(Channel):
    type_name = "wecom"

    def __init__(self, options: dict[str, Any]) -> None:
        super().__init__(options)
        self._webhook_url = require_option(self.type_name, options, "webhook_url")

    def send(self, message: Message) -> None:
        if message.is_markdown:
            content = message.text
            if message.title:
                content = f"**{message.title}**\n{content}"
            payload = {"msgtype": "markdown", "markdown": {"content": content}}
        else:
            payload = {"msgtype": "text", "text": {"content": message.text}}

        status, body, error = post_json(self._session, self._webhook_url, payload)
        if error:
            raise ChannelError(self.type_name, error)
        errcode = body.get("errcode")
        if status != 200 or errcode != 0:
            detail = body.get("errmsg") or f"HTTP {status}"
            raise ChannelError(self.type_name, f"status={status} errcode={errcode} msg={detail}")
