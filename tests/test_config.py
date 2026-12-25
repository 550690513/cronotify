"""Tests for configuration loading."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from apscheduler.triggers.cron import CronTrigger

from cronotify.config import (
    AmbiguousJobError,
    AppConfig,
    ChannelConfig,
    ConfigError,
    JobConfig,
    UnknownJobError,
    cron_trigger,
    load_config,
)

BASE_CONFIG = """
defaults:
  timezone: Asia/Shanghai

jobs:
  - name: weekly-report
    cron: "0 15 * * 5"
    message: 请及时更新周报
    channel:
      type: feishu
      webhook_url: ${FEISHU_WEBHOOK_URL}
      webhook_secret: ${FEISHU_WEBHOOK_SECRET}
"""


def _write_config(tmp_path: Path, content: str) -> Path:
    config = tmp_path / "config.yaml"
    config.write_text(content, encoding="utf-8")
    return config


def _load(tmp_path: Path, content: str, monkeypatch, env: dict | None = None) -> AppConfig:
    for key, value in (env or {}).items():
        monkeypatch.setenv(key, value)
    # 隔离真实项目根目录的 .env，避免 load_dotenv() 注入无关变量
    monkeypatch.chdir(tmp_path)
    return load_config(_write_config(tmp_path, content))


FEISHU_ENV = {
    "FEISHU_WEBHOOK_URL": "https://example.com/hook",
    "FEISHU_WEBHOOK_SECRET": "sec",
}


def test_load_single_job(tmp_path, monkeypatch):
    app_config = _load(tmp_path, BASE_CONFIG, monkeypatch, env=FEISHU_ENV)

    assert len(app_config.jobs) == 1
    job = app_config.jobs[0]
    assert job.name == "weekly-report"
    assert job.cron == "0 15 * * 5"
    assert job.message == "请及时更新周报"
    assert job.timezone == "Asia/Shanghai"
    assert job.channel.type == "feishu"
    assert job.channel.options["webhook_url"] == "https://example.com/hook"
    assert job.channel.options["webhook_secret"] == "sec"


def test_missing_env_var_raises(tmp_path, monkeypatch):
    for key in FEISHU_ENV:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConfigError, match="FEISHU_WEBHOOK_URL"):
        load_config(_write_config(tmp_path, BASE_CONFIG))


def test_env_var_default_syntax(tmp_path, monkeypatch):
    monkeypatch.setenv("FEISHU_WEBHOOK_URL", "https://example.com/hook")
    monkeypatch.delenv("FEISHU_WEBHOOK_SECRET", raising=False)
    content = BASE_CONFIG.replace("${FEISHU_WEBHOOK_SECRET}", "${FEISHU_WEBHOOK_SECRET:-}")

    app_config = _load(tmp_path, content, monkeypatch)
    assert app_config.jobs[0].channel.options["webhook_secret"] == ""


def test_job_overrides_default_timezone(tmp_path, monkeypatch):
    content = BASE_CONFIG.replace("    cron:", "    timezone: Europe/Berlin\n    cron:")
    app_config = _load(tmp_path, content, monkeypatch, env=FEISHU_ENV)
    assert app_config.jobs[0].timezone == "Europe/Berlin"


def test_defaults_channel_used_when_job_omits_channel(tmp_path, monkeypatch):
    content = """
defaults:
  timezone: Asia/Shanghai
  channel:
    type: webhook
    url: ${ALERT_URL}

jobs:
  - name: j1
    cron: "0 9 * * mon"
    message: hello
"""
    app_config = _load(tmp_path, content, monkeypatch, env={"ALERT_URL": "https://a.example/x"})
    assert app_config.jobs[0].channel.type == "webhook"
    assert app_config.jobs[0].channel.options["url"] == "https://a.example/x"


def test_channel_options_accept_kebab_case(tmp_path, monkeypatch):
    content = """
jobs:
  - name: j1
    cron: "0 9 * * mon"
    message: hello
    channel:
      type: feishu
      webhook-url: ${FEISHU_WEBHOOK_URL}
"""
    app_config = _load(tmp_path, content, monkeypatch, env={"FEISHU_WEBHOOK_URL": "u"})
    assert app_config.jobs[0].channel.options["webhook_url"] == "u"


def test_format_and_title_parsed(tmp_path, monkeypatch):
    content = """
jobs:
  - name: j1
    cron: "0 9 * * mon"
    format: markdown
    title: 周报提醒
    message: "**正文**"
    channel:
      type: feishu
      webhook_url: u
"""
    app_config = _load(tmp_path, content, monkeypatch)
    assert app_config.jobs[0].format == "markdown"
    assert app_config.jobs[0].title == "周报提醒"


def test_format_defaults_to_text_and_title_optional(tmp_path, monkeypatch):
    content = """
jobs:
  - name: j1
    cron: "0 9 * * mon"
    message: hello
    channel:
      type: webhook
      url: u
"""
    app_config = _load(tmp_path, content, monkeypatch)
    assert app_config.jobs[0].format == "text"
    assert app_config.jobs[0].title is None


def test_invalid_format(tmp_path, monkeypatch):
    content = """
jobs:
  - name: j1
    cron: "0 9 * * mon"
    format: rich
    message: hello
    channel:
      type: webhook
      url: u
"""
    with pytest.raises(ConfigError, match="'format'"):
        load_config(_write_config(tmp_path, content))


def test_duplicate_job_name(tmp_path, monkeypatch):
    jobs_section = BASE_CONFIG.split("jobs:", 1)[1]
    content = BASE_CONFIG + jobs_section  # same job appears twice
    with pytest.raises(ConfigError, match="duplicate job name 'weekly-report'"):
        load_config(_write_config(tmp_path, content))


def test_missing_required_field(tmp_path, monkeypatch):
    content = """
jobs:
  - name: j1
    cron: "0 9 * * mon"
    channel:
      type: webhook
      url: https://a.example/x
"""
    with pytest.raises(ConfigError, match="'message' is required"):
        load_config(_write_config(tmp_path, content))


def test_invalid_cron(tmp_path, monkeypatch):
    content = BASE_CONFIG.replace('cron: "0 15 * * 5"', 'cron: "0 15 * *"')
    with pytest.raises(ConfigError, match="invalid cron expression"):
        load_config(_write_config(tmp_path, content))


def test_invalid_timezone(tmp_path, monkeypatch):
    content = BASE_CONFIG.replace("timezone: Asia/Shanghai", "timezone: Mars/Olympus")
    with pytest.raises(ConfigError, match="invalid timezone"):
        load_config(_write_config(tmp_path, content))


def test_missing_config_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConfigError, match="config file not found"):
        load_config()


def test_standard_cron_dow_numbers(tmp_path, monkeypatch):
    app_config = _load(tmp_path, BASE_CONFIG, monkeypatch, env=FEISHU_ENV)
    trigger = cron_trigger(app_config.jobs[0])
    assert isinstance(trigger, CronTrigger)
    # 2026-01-01 is a Thursday; classic cron "5" means Friday (python weekday 4)
    start = datetime(2026, 1, 1, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    nxt = trigger.get_next_fire_time(None, start)
    assert nxt is not None and nxt.weekday() == 4


def _job(name: str) -> JobConfig:
    return JobConfig(
        name=name,
        cron="0 9 * * mon",
        message="m",
        timezone="Asia/Shanghai",
        channel=ChannelConfig(type="webhook", options={"url": "https://x"}),
    )


def test_resolve_job_single():
    app_config = AppConfig(jobs=(_job("a"),))
    assert app_config.resolve_job(None).name == "a"
    assert app_config.resolve_job("a").name == "a"


def test_resolve_job_multiple_requires_name():
    app_config = AppConfig(jobs=(_job("a"), _job("b")))
    with pytest.raises(AmbiguousJobError):
        app_config.resolve_job(None)


def test_get_job_unknown():
    app_config = AppConfig(jobs=(_job("a"),))
    with pytest.raises(UnknownJobError):
        app_config.get_job("nope")
