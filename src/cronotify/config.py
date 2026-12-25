"""Application configuration: YAML job definitions with ${ENV_VAR} interpolation."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv

DEFAULT_CONFIG_FILE = "config.yaml"
DEFAULT_TIMEZONE = "Asia/Shanghai"
VALID_MESSAGE_FORMATS = ("text", "markdown")

# ${VAR} or ${VAR:-default}
_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^{}]*))?\}")

# Standard cron day-of-week numbers (0/7=sun .. 6=sat).
_SIMPLE_DOW_PATTERN = re.compile(r"^[0-7]([,-][0-7])*$")
_DOW_NAMES = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")


class ConfigError(ValueError):
    """Raised when the configuration is missing, malformed or incomplete."""


class UnknownJobError(ConfigError):
    """Raised when a referenced job name is not configured."""


class AmbiguousJobError(ConfigError):
    """Raised when a job must be selected but several are configured."""


@dataclass(frozen=True)
class ChannelConfig:
    type: str
    options: dict[str, Any]


@dataclass(frozen=True)
class JobConfig:
    name: str
    cron: str
    message: str
    timezone: str
    channel: ChannelConfig
    format: str = "text"  # "text" | "markdown"
    title: str | None = None


@dataclass(frozen=True)
class AppConfig:
    jobs: tuple[JobConfig, ...]

    @property
    def job_names(self) -> list[str]:
        return [job.name for job in self.jobs]

    def get_job(self, name: str) -> JobConfig:
        for job in self.jobs:
            if job.name == name:
                return job
        raise UnknownJobError(
            f"unknown job {name!r}; available jobs: {', '.join(self.job_names) or '<none>'}"
        )

    def resolve_job(self, name: str | None) -> JobConfig:
        """Return the named job, or the only job when exactly one is configured."""

        if name:
            return self.get_job(name)
        if len(self.jobs) == 1:
            return self.jobs[0]
        raise AmbiguousJobError(
            "multiple jobs configured; specify one of: " + ", ".join(self.job_names)
        )


def cron_trigger(job: JobConfig) -> CronTrigger:
    """Build the APScheduler trigger for a job (validates cron and timezone)."""

    try:
        tzinfo = ZoneInfo(job.timezone)
    except Exception as exc:  # ZoneInfoNotFoundError subclasses KeyError
        raise ConfigError(f"job {job.name!r}: invalid timezone {job.timezone!r}") from exc

    try:
        return CronTrigger.from_crontab(_normalize_cron(job.cron), timezone=tzinfo)
    except ValueError as exc:
        raise ConfigError(
            f"job {job.name!r}: invalid cron expression {job.cron!r}: {exc}"
        ) from exc


def _normalize_cron(expr: str) -> str:
    """Map classic-cron day-of-week numbers to weekday names.

    APScheduler numbers weekdays mon=0..sun=6 while classic cron uses
    sun=0..sat=6 (and 7 also means sun); named values remove the ambiguity.
    """
    fields = expr.split()
    if len(fields) != 5 or not _SIMPLE_DOW_PATTERN.match(fields[4]):
        return expr
    fields[4] = re.sub(r"[0-7]", lambda m: _DOW_NAMES[int(m.group(0)) % 7], fields[4])
    return " ".join(fields)


def _env_replace(match: re.Match[str]) -> str:
    name, default = match.group(1), match.group(2)
    value = os.getenv(name)
    if value is None:
        if default is None:
            raise ConfigError(
                f"environment variable {name!r} referenced by config is not set"
            )
        return default
    return value


def _interpolate(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV_PATTERN.sub(_env_replace, value)
    if isinstance(value, dict):
        return {key: _interpolate(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_interpolate(item) for item in value]
    return value


def _parse_channel(value: Any, *, context: str) -> ChannelConfig | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ConfigError(f"{context}: channel must be a mapping")
    channel_type = str(value.get("type") or "").strip()
    if not channel_type:
        raise ConfigError(f"{context}: 'type' is required")
    options = {
        str(key).replace("-", "_"): item for key, item in value.items() if key != "type"
    }
    return ChannelConfig(type=channel_type, options=options)


def _parse_job(
    item: Any,
    index: int,
    default_timezone: str,
    default_channel: ChannelConfig | None,
) -> JobConfig:
    context = f"jobs[{index}]"
    if not isinstance(item, dict):
        raise ConfigError(f"{context}: job must be a mapping")

    name = str(item.get("name") or "").strip()
    if not name:
        raise ConfigError(f"{context}: 'name' is required")
    context = f"job {name!r}"

    message = str(item.get("message") or "").strip()
    if not message:
        raise ConfigError(f"{context}: 'message' is required")

    cron = str(item.get("cron") or "").strip()
    if not cron:
        raise ConfigError(f"{context}: 'cron' is required")

    timezone = str(item.get("timezone") or default_timezone).strip()

    message_format = str(item.get("format") or "text").strip().lower()
    if message_format not in VALID_MESSAGE_FORMATS:
        raise ConfigError(
            f"{context}: 'format' must be one of {VALID_MESSAGE_FORMATS}, got {message_format!r}"
        )
    title = str(item.get("title") or "").strip() or None

    channel = _parse_channel(item.get("channel"), context=f"{context}.channel")
    if channel is None:
        if default_channel is None:
            raise ConfigError(
                f"{context}: 'channel' is required (no defaults.channel configured)"
            )
        channel = default_channel

    job = JobConfig(
        name=name,
        cron=cron,
        message=message,
        timezone=timezone,
        channel=channel,
        format=message_format,
        title=title,
    )
    cron_trigger(job)  # validates cron expression and timezone
    return job


def load_config(config_file: str | Path | None = None) -> AppConfig:
    """Load .env for secrets, parse and validate the YAML config file."""

    path = Path(config_file) if config_file is not None else Path(DEFAULT_CONFIG_FILE)
    if not path.is_file():
        raise ConfigError(f"config file not found: {path.resolve()}")

    # .env lookup: next to the config file first, then the current directory
    # (explicit paths avoid python-dotenv's caller-frame-based search).
    for env_file in (path.parent / ".env", Path.cwd() / ".env"):
        if env_file.is_file():
            load_dotenv(env_file)
            break

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("config root must be a mapping")

    data = _interpolate(raw)

    defaults = data.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise ConfigError("'defaults' must be a mapping")
    default_timezone = str(defaults.get("timezone") or DEFAULT_TIMEZONE).strip()
    default_channel = _parse_channel(defaults.get("channel"), context="defaults.channel")

    jobs_raw = data.get("jobs")
    if not isinstance(jobs_raw, list) or not jobs_raw:
        raise ConfigError("'jobs' must be a non-empty list")

    jobs: list[JobConfig] = []
    seen: set[str] = set()
    for index, item in enumerate(jobs_raw):
        job = _parse_job(item, index, default_timezone, default_channel)
        if job.name in seen:
            raise ConfigError(f"duplicate job name {job.name!r}")
        seen.add(job.name)
        jobs.append(job)

    return AppConfig(jobs=tuple(jobs))
