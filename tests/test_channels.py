"""Tests for notification channels."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import urllib.parse
from typing import Any

import pytest
import requests

from cronotify.channels import CHANNEL_TYPES, create_channel
from cronotify.channels.base import ChannelError, Message, post_json
from cronotify.channels.dingtalk import DingTalkChannel, _signed_url
from cronotify.channels.feishu import FeishuChannel, build_text_payload
from cronotify.channels.wecom import WeComChannel
from cronotify.channels.webhook import WebhookChannel
from cronotify.config import ChannelConfig, ConfigError


class FakeResponse:
    def __init__(self, status_code: int = 200, body: dict | None = None):
        self.status_code = status_code
        self._body = body if body is not None else {}

    def json(self) -> dict:
        return self._body

    @property
    def text(self) -> str:
        return json.dumps(self._body)


class FakeSession:
    def __init__(self, responses: list[Any]):
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def post(self, url, json=None, timeout=None):
        self.calls.append({"url": url, "payload": json, "timeout": timeout})
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        return item


def _msg(text: str, **kwargs) -> Message:
    return Message(text=text, **kwargs)


# --- feishu: text -------------------------------------------------------------


def test_feishu_payload_without_secret():
    payload = build_text_payload("hello")
    assert payload == {"msg_type": "text", "content": {"text": "hello"}}


def test_feishu_payload_with_secret_has_sign():
    payload = build_text_payload("hello", secret="secret123")
    assert payload["msg_type"] == "text"
    assert "timestamp" in payload and "sign" in payload
    string_to_sign = f"{payload['timestamp']}\nsecret123"
    expected = base64.b64encode(
        hmac.new(string_to_sign.encode(), digestmod=hashlib.sha256).digest()
    ).decode()
    assert payload["sign"] == expected


def test_feishu_send_text_success():
    channel = FeishuChannel({"webhook_url": "https://example.com/hook"})
    session = FakeSession([FakeResponse(200, {"code": 0, "msg": "success"})])
    channel._session = session
    channel.send(_msg("hello"))
    assert session.calls[0]["payload"]["msg_type"] == "text"


def test_feishu_send_legacy_status_code_body():
    channel = FeishuChannel({"webhook_url": "https://example.com/hook"})
    channel._session = FakeSession([FakeResponse(200, {"StatusCode": 0})])
    channel.send(_msg("hello"))


def test_feishu_send_business_error():
    channel = FeishuChannel({"webhook_url": "https://example.com/hook"})
    channel._session = FakeSession([FakeResponse(200, {"code": 19021, "msg": "sign match fail"})])
    with pytest.raises(ChannelError, match="19021"):
        channel.send(_msg("hello"))


def test_feishu_send_transport_error_after_retries(monkeypatch):
    monkeypatch.setattr("cronotify.channels.base.time.sleep", lambda _: None)
    channel = FeishuChannel({"webhook_url": "https://example.com/hook"})
    channel._session = FakeSession([requests.ConnectionError("boom")])
    with pytest.raises(ChannelError, match="boom"):
        channel.send(_msg("hello"))


# --- feishu: markdown card ------------------------------------------------------


def test_feishu_markdown_card_without_title():
    channel = FeishuChannel({"webhook_url": "https://example.com/hook"})
    session = FakeSession([FakeResponse(200, {"code": 0})])
    channel._session = session
    channel.send(_msg("**hi** [link](https://x)", format="markdown"))

    payload = session.calls[0]["payload"]
    assert payload["msg_type"] == "interactive"
    card = payload["card"]
    assert card["elements"] == [{"tag": "markdown", "content": "**hi** [link](https://x)"}]
    assert "header" not in card


def test_feishu_markdown_card_with_title():
    channel = FeishuChannel({"webhook_url": "https://example.com/hook"})
    session = FakeSession([FakeResponse(200, {"code": 0})])
    channel._session = session
    channel.send(_msg("正文", format="markdown", title="周报提醒"))

    header = session.calls[0]["payload"]["card"]["header"]
    assert header["title"] == {"tag": "plain_text", "content": "周报提醒"}


def test_feishu_markdown_card_is_signed():
    channel = FeishuChannel({"webhook_url": "https://example.com/hook", "webhook_secret": "sec"})
    session = FakeSession([FakeResponse(200, {"code": 0})])
    channel._session = session
    channel.send(_msg("**hi**", format="markdown"))

    payload = session.calls[0]["payload"]
    assert "timestamp" in payload and "sign" in payload
    string_to_sign = f"{payload['timestamp']}\nsec"
    expected = base64.b64encode(
        hmac.new(string_to_sign.encode(), digestmod=hashlib.sha256).digest()
    ).decode()
    assert payload["sign"] == expected


# --- dingtalk ----------------------------------------------------------------


def test_dingtalk_signed_url():
    url = _signed_url("https://oapi.example/robot/send?access_token=x", "secret", 1700000000000)
    assert "timestamp=1700000000000" in url
    expected = base64.b64encode(
        hmac.new(b"secret", b"1700000000000\nsecret", hashlib.sha256).digest()
    ).decode()
    assert urllib.parse.quote_plus(expected) in url


def test_dingtalk_send_text_success():
    channel = DingTalkChannel(
        {"webhook_url": "https://oapi.example/robot/send?access_token=x", "secret": "s"}
    )
    session = FakeSession([FakeResponse(200, {"errcode": 0, "errmsg": "ok"})])
    channel._session = session
    channel.send(_msg("hello"))

    call = session.calls[0]
    assert "timestamp=" in call["url"] and "sign=" in call["url"]
    assert call["payload"] == {"msgtype": "text", "text": {"content": "hello"}}


def test_dingtalk_send_markdown():
    channel = DingTalkChannel({"webhook_url": "https://oapi.example/robot/send"})
    session = FakeSession([FakeResponse(200, {"errcode": 0, "errmsg": "ok"})])
    channel._session = session
    channel.send(_msg("**hi**", format="markdown", title="标题"))
    assert session.calls[0]["payload"] == {
        "msgtype": "markdown",
        "markdown": {"title": "标题", "text": "**hi**"},
    }


def test_dingtalk_markdown_title_falls_back_to_first_line():
    channel = DingTalkChannel({"webhook_url": "https://oapi.example/robot/send"})
    session = FakeSession([FakeResponse(200, {"errcode": 0, "errmsg": "ok"})])
    channel._session = session
    channel.send(_msg("第一行\n第二行", format="markdown"))
    assert session.calls[0]["payload"]["markdown"]["title"] == "第一行"


def test_dingtalk_send_error():
    channel = DingTalkChannel({"webhook_url": "https://oapi.example/robot/send"})
    channel._session = FakeSession([FakeResponse(200, {"errcode": 310000, "errmsg": "keyword miss"})])
    with pytest.raises(ChannelError, match="310000"):
        channel.send(_msg("hello"))


# --- wecom -------------------------------------------------------------------


def test_wecom_send_text_success():
    channel = WeComChannel({"webhook_url": "https://qyapi.example/send"})
    session = FakeSession([FakeResponse(200, {"errcode": 0, "errmsg": "ok"})])
    channel._session = session
    channel.send(_msg("hello"))
    assert session.calls[0]["payload"] == {"msgtype": "text", "text": {"content": "hello"}}


def test_wecom_send_markdown_with_title():
    channel = WeComChannel({"webhook_url": "https://qyapi.example/send"})
    session = FakeSession([FakeResponse(200, {"errcode": 0, "errmsg": "ok"})])
    channel._session = session
    channel.send(_msg("正文", format="markdown", title="标题"))
    assert session.calls[0]["payload"] == {
        "msgtype": "markdown",
        "markdown": {"content": "**标题**\n正文"},
    }


def test_wecom_send_markdown_without_title():
    channel = WeComChannel({"webhook_url": "https://qyapi.example/send"})
    session = FakeSession([FakeResponse(200, {"errcode": 0, "errmsg": "ok"})])
    channel._session = session
    channel.send(_msg("正文", format="markdown"))
    assert session.calls[0]["payload"]["markdown"]["content"] == "正文"


def test_wecom_send_error():
    channel = WeComChannel({"webhook_url": "https://qyapi.example/send"})
    channel._session = FakeSession([FakeResponse(200, {"errcode": 93000, "errmsg": "invalid"})])
    with pytest.raises(ChannelError, match="93000"):
        channel.send(_msg("hello"))


# --- generic webhook -----------------------------------------------------------


def test_webhook_send_text_success():
    channel = WebhookChannel({"url": "https://collector.example/hook"})
    session = FakeSession([FakeResponse(200, {"status": "received"})])
    channel._session = session
    channel.send(_msg("hello"))
    assert session.calls[0]["payload"] == {"text": "hello"}


def test_webhook_send_markdown_includes_format_and_title():
    channel = WebhookChannel({"url": "https://collector.example/hook"})
    session = FakeSession([FakeResponse(200, {})])
    channel._session = session
    channel.send(_msg("**hi**", format="markdown", title="T"))
    assert session.calls[0]["payload"] == {"text": "**hi**", "format": "markdown", "title": "T"}


def test_webhook_send_2xx_is_success():
    channel = WebhookChannel({"url": "https://collector.example/hook"})
    channel._session = FakeSession([FakeResponse(204, {})])
    channel.send(_msg("hello"))


def test_webhook_send_error_status():
    channel = WebhookChannel({"url": "https://collector.example/hook"})
    channel._session = FakeSession([FakeResponse(400, {"message": "bad request"})])
    with pytest.raises(ChannelError, match="400"):
        channel.send(_msg("hello"))


# --- shared helpers ----------------------------------------------------------


def test_missing_required_option_raises_config_error():
    with pytest.raises(ConfigError, match="webhook_url"):
        FeishuChannel({})


def test_post_json_retries_transient_status(monkeypatch):
    monkeypatch.setattr("cronotify.channels.base.time.sleep", lambda _: None)
    session = FakeSession([FakeResponse(500, {"msg": "oops"}), FakeResponse(200, {"code": 0})])
    status, body, error = post_json(session, "https://x", {})
    assert (status, body, error) == (200, {"code": 0}, None)
    assert len(session.calls) == 2


def test_post_json_no_retry_on_client_error():
    session = FakeSession([FakeResponse(400, {"msg": "bad"})])
    status, _, error = post_json(session, "https://x", {})
    assert status == 400
    assert error is None
    assert len(session.calls) == 1


def test_post_json_returns_transport_error_when_exhausted(monkeypatch):
    monkeypatch.setattr("cronotify.channels.base.time.sleep", lambda _: None)
    session = FakeSession([requests.ConnectionError("down")])
    status, body, error = post_json(session, "https://x", {})
    assert (status, body) == (0, {})
    assert "down" in error


# --- registry / factory --------------------------------------------------------


def test_channel_types_registry():
    assert set(CHANNEL_TYPES) == {"feishu", "dingtalk", "wecom", "webhook"}


def test_create_channel_returns_instance():
    channel = create_channel(ChannelConfig(type="wecom", options={"webhook_url": "u"}))
    assert isinstance(channel, WeComChannel)


def test_create_channel_unknown_type():
    with pytest.raises(ConfigError, match="unknown channel type"):
        create_channel(ChannelConfig(type="pigeon", options={}))
