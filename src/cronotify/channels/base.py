"""Notification channel abstraction and shared HTTP helpers."""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import requests

from ..config import ConfigError

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
RETRYABLE_MESSAGES = ("internal error", "system busy", "try again", "timeout")


@dataclass(frozen=True)
class Message:
    """Notification content in plain text or markdown form."""

    text: str
    format: str = "text"  # "text" | "markdown"
    title: str | None = None

    @property
    def is_markdown(self) -> bool:
        return self.format == "markdown"


class ChannelError(RuntimeError):
    """Raised when a notification fails to be delivered."""

    def __init__(self, channel_type: str, detail: str) -> None:
        super().__init__(f"[{channel_type}] {detail}")
        self.channel_type = channel_type
        self.detail = detail


def require_option(channel_type: str, options: dict[str, Any], key: str) -> str:
    """Return a required non-empty string option or raise ConfigError."""

    value = options.get(key)
    if value is None or not str(value).strip():
        raise ConfigError(f"channel {channel_type!r} requires option {key!r}")
    return str(value).strip()


def optional_option(channel_type: str, options: dict[str, Any], key: str) -> str | None:
    """Return a stripped string option, or None when unset/blank."""

    value = options.get(key)
    if value is None or not str(value).strip():
        return None
    return str(value).strip()


def post_json(
    session: requests.Session,
    url: str,
    payload: dict[str, Any],
    *,
    timeout: float = 10.0,
    retries: int = 2,
) -> tuple[int, dict[str, Any], str | None]:
    """POST a JSON payload, retrying transient failures with backoff.

    Returns ``(status, body, error)``. ``error`` is set only when the request
    failed at the transport level after all retries (``status`` is 0 then);
    response-body errors are left for the channel to interpret.
    """
    for attempt in range(retries + 1):
        try:
            resp = session.post(url, json=payload, timeout=timeout)
        except requests.RequestException as exc:
            if attempt >= retries:
                return 0, {}, str(exc)
            logger.warning(
                "HTTP request failed (attempt %d/%d): %s", attempt + 1, retries + 1, exc
            )
        else:
            status = resp.status_code
            try:
                body = resp.json()
            except ValueError:
                body = {}

            body_message = str(body.get("msg") or body.get("errmsg") or "")
            retryable = status in RETRYABLE_STATUS or any(
                marker in body_message.lower() for marker in RETRYABLE_MESSAGES
            )
            if not retryable or attempt >= retries:
                return status, body, None
            logger.warning(
                "Retryable response (attempt %d/%d, status=%d): %s",
                attempt + 1,
                retries + 1,
                status,
                body_message or "no body",
            )
        time.sleep(min(2**attempt, 4))

    raise AssertionError("unreachable")  # pragma: no cover


class Channel(ABC):
    """A delivery channel for notifications."""

    type_name: str = ""

    def __init__(self, options: dict[str, Any]) -> None:
        self._session = requests.Session()

    @abstractmethod
    def send(self, message: Message) -> None:
        """Send ``message`` or raise :class:`ChannelError`."""

    def close(self) -> None:
        self._session.close()
