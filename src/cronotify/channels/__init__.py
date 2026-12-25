"""Notification channels: registry and factory."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..config import ChannelConfig, ConfigError
from .base import Channel, ChannelError, Message
from .dingtalk import DingTalkChannel
from .feishu import FeishuChannel
from .webhook import WebhookChannel
from .wecom import WeComChannel

if TYPE_CHECKING:
    from ..config import AppConfig

_REGISTRY: dict[str, type[Channel]] = {
    cls.type_name: cls
    for cls in (FeishuChannel, DingTalkChannel, WeComChannel, WebhookChannel)
}

CHANNEL_TYPES: tuple[str, ...] = tuple(_REGISTRY)

__all__ = [
    "CHANNEL_TYPES",
    "Channel",
    "ChannelError",
    "DingTalkChannel",
    "Message",
    "FeishuChannel",
    "WeComChannel",
    "WebhookChannel",
    "build_channels",
    "create_channel",
    "register",
]


def register(channel_cls: type[Channel]) -> type[Channel]:
    """Register a :class:`Channel` subclass under its ``type_name``."""

    _REGISTRY[channel_cls.type_name] = channel_cls
    return channel_cls


def create_channel(channel_config: ChannelConfig) -> Channel:
    cls = _REGISTRY.get(channel_config.type)
    if cls is None:
        raise ConfigError(
            f"unknown channel type {channel_config.type!r}; available: {', '.join(CHANNEL_TYPES)}"
        )
    return cls(channel_config.options)


def build_channels(config: "AppConfig") -> dict[str, Channel]:
    """Create a channel instance per configured job (used for eager validation)."""

    return {job.name: create_channel(job.channel) for job in config.jobs}
