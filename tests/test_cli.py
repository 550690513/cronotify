"""Tests for the CLI."""

from __future__ import annotations

import pytest

from cronotify.cli import main

CONFIG = """
defaults:
  timezone: Asia/Shanghai

jobs:
  - name: weekly
    cron: "0 15 * * 5"
    message: hello
    channel:
      type: webhook
      url: https://example.com/hook
"""


@pytest.fixture
def project_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text(CONFIG, encoding="utf-8")
    return tmp_path


def test_jobs_command_lists_configured_jobs(project_dir, capsys):
    assert main(["jobs"]) == 0
    out = capsys.readouterr().out
    assert "weekly" in out
    assert "0 15 * * 5" in out
    assert "webhook" in out


def test_missing_config_file_returns_2(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["jobs"]) == 2
    assert "配置错误" in capsys.readouterr().err


def test_send_unknown_job_returns_2(project_dir, capsys):
    assert main(["send", "--job", "nope"]) == 2
    assert "配置错误" in capsys.readouterr().err


def test_help_lists_commands(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    for command in ("run", "send", "serve", "jobs"):
        assert command in out
