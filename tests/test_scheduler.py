"""Tests for scheduling."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from cronotify.channels.base import Channel, ChannelError, Message
from cronotify.config import AppConfig, ChannelConfig, JobConfig, UnknownJobError
from cronotify.scheduler import build_scheduler, resolve_jobs, send_job


class RecordingChannel(Channel):
    type_name = "recording"

    def __init__(self, options=None):
        super().__init__(options or {})
        self.sent: list[Message] = []
        self.fail_with: Exception | None = None

    def send(self, message: Message) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.sent.append(message)


def _job(
    name: str,
    cron: str = "0 9 * * mon",
    channel_type: str = "recording",
    **job_kwargs,
) -> JobConfig:
    job_kwargs.setdefault("message", "msg")
    return JobConfig(
        name=name,
        cron=cron,
        timezone="Asia/Shanghai",
        channel=ChannelConfig(type=channel_type, options={}),
        **job_kwargs,
    )


@pytest.fixture
def channels(monkeypatch):
    made: dict[str, RecordingChannel] = {}

    def fake_create(channel_config):
        if channel_config.type not in made:
            made[channel_config.type] = RecordingChannel()
        return made[channel_config.type]

    monkeypatch.setattr("cronotify.scheduler.create_channel", fake_create)
    return made


def test_resolve_jobs_all_and_subset():
    app_config = AppConfig(jobs=(_job("a"), _job("b")))
    assert [job.name for job in resolve_jobs(app_config)] == ["a", "b"]
    assert [job.name for job in resolve_jobs(app_config, ["b"])] == ["b"]


def test_resolve_jobs_unknown_name():
    app_config = AppConfig(jobs=(_job("a"),))
    with pytest.raises(UnknownJobError):
        resolve_jobs(app_config, ["nope"])


def test_send_job_uses_configured_message(channels):
    app_config = AppConfig(jobs=(_job("a", channel_type="rec-a"),))
    send_job(app_config, "a")
    assert channels["rec-a"].sent[0].text == "msg"
    assert channels["rec-a"].sent[0].format == "text"


def test_send_job_carries_format_and_title(channels):
    app_config = AppConfig(
        jobs=(
            _job(
                "a",
                channel_type="rec-a",
                format="markdown",
                title="标题",
                message="**正文**",
            ),
        )
    )
    send_job(app_config, "a")
    message = channels["rec-a"].sent[0]
    assert message.format == "markdown"
    assert message.title == "标题"
    assert message.text == "**正文**"


def test_send_job_message_override(channels):
    app_config = AppConfig(jobs=(_job("a", channel_type="rec-a"),))
    send_job(app_config, "a", message="override")
    assert channels["rec-a"].sent[0].text == "override"


def test_send_job_unknown_job():
    app_config = AppConfig(jobs=(_job("a"),))
    with pytest.raises(UnknownJobError):
        send_job(app_config, "nope")


def test_send_job_channel_error_propagates(channels):
    app_config = AppConfig(jobs=(_job("a", channel_type="rec-a"),))
    channels.setdefault("rec-a", RecordingChannel()).fail_with = ChannelError(
        "recording", "boom"
    )
    with pytest.raises(ChannelError):
        send_job(app_config, "a")


def test_build_scheduler_registers_all_jobs(channels):
    app_config = AppConfig(
        jobs=(
            _job("a", cron="0 15 * * 5", channel_type="rec-a"),
            _job("b", cron="0 10 * * mon", channel_type="rec-b"),
        )
    )
    scheduler = build_scheduler(app_config)

    ids = {job.id for job in scheduler.get_jobs()}
    assert ids == {"a", "b"}


def test_build_scheduler_standard_cron_dow(channels):
    app_config = AppConfig(jobs=(_job("a", cron="0 15 * * 5", channel_type="rec-a"),))
    scheduler = build_scheduler(app_config)

    trigger = scheduler.get_jobs()[0].trigger
    start = datetime(2026, 1, 1, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    nxt = trigger.get_next_fire_time(None, start)
    assert nxt is not None and nxt.weekday() == 4  # Friday


def test_scheduler_task_survives_channel_failure(channels):
    app_config = AppConfig(jobs=(_job("a", channel_type="rec-a"),))
    channel = channels.setdefault("rec-a", RecordingChannel())
    scheduler = build_scheduler(app_config)
    channel.fail_with = ChannelError("recording", "boom")

    scheduled = scheduler.get_jobs()[0]
    scheduled.func()  # must not raise

    assert channel.sent == []
