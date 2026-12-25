"""Tests for the HTTP API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from cronotify.channels.base import ChannelError, Message
from cronotify.config import AppConfig, ChannelConfig, JobConfig
from cronotify.http_server import create_app


class FakeChannel:
    def __init__(self) -> None:
        self.sent: list[Message] = []
        self.fail_with: ChannelError | None = None

    def send(self, message: Message) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.sent.append(message)


@pytest.fixture
def fake_channels(monkeypatch):
    made: dict[str, FakeChannel] = {}

    def fake_create(channel_config):
        if channel_config.type not in made:
            made[channel_config.type] = FakeChannel()
        return made[channel_config.type]

    monkeypatch.setattr(
        "cronotify.http_server.build_channels",
        lambda app_config: {job.name: fake_create(job.channel) for job in app_config.jobs},
    )
    return made


def _job(name: str, channel_type: str) -> JobConfig:
    return JobConfig(
        name=name,
        cron="0 15 * * 5",
        message="default msg",
        timezone="Asia/Shanghai",
        channel=ChannelConfig(type=channel_type, options={}),
    )


def _app(jobs: list[JobConfig] | None = None):
    jobs = jobs or [_job("weekly", "fake-weekly")]
    return create_app(AppConfig(jobs=tuple(jobs)))


def test_health(fake_channels):
    client = TestClient(_app())
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_notify_single_job_without_body(fake_channels):
    client = TestClient(_app())
    resp = client.post("/notify")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "job": "weekly", "message": "default msg"}
    assert fake_channels["fake-weekly"].sent[0].text == "default msg"


def test_notify_message_override(fake_channels):
    client = TestClient(_app())
    resp = client.post("/notify", json={"message": "hi"})
    assert resp.status_code == 200
    assert resp.json()["message"] == "hi"
    assert fake_channels["fake-weekly"].sent[0].text == "hi"


def test_notify_specific_job_with_multiple(fake_channels):
    client = TestClient(_app([_job("weekly", "fake-weekly"), _job("monthly", "fake-monthly")]))
    resp = client.post("/notify", json={"job": "monthly"})
    assert resp.status_code == 200
    assert resp.json()["job"] == "monthly"
    assert fake_channels["fake-monthly"].sent[0].text == "default msg"


def test_notify_requires_job_when_multiple(fake_channels):
    client = TestClient(_app([_job("weekly", "fake-weekly"), _job("monthly", "fake-monthly")]))
    resp = client.post("/notify")
    assert resp.status_code == 400
    assert "monthly" in resp.json()["detail"]


def test_notify_unknown_job(fake_channels):
    client = TestClient(_app())
    resp = client.post("/notify", json={"job": "nope"})
    assert resp.status_code == 404


def test_notify_channel_failure(fake_channels):
    client = TestClient(_app())
    fake_channels["fake-weekly"].fail_with = ChannelError("feishu", "boom")
    resp = client.post("/notify")
    assert resp.status_code == 502
    assert "boom" in resp.json()["detail"]
