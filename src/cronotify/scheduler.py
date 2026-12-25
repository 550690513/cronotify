"""Cron-based scheduling of configured jobs."""

from __future__ import annotations

import logging

from apscheduler.schedulers.blocking import BlockingScheduler

from .channels import Channel, Message, create_channel
from .config import AppConfig, JobConfig, UnknownJobError, cron_trigger

logger = logging.getLogger(__name__)


def resolve_jobs(
    app_config: AppConfig, job_names: list[str] | None = None
) -> list[JobConfig]:
    """Return the jobs to schedule, optionally filtered by name."""

    if not job_names:
        return list(app_config.jobs)
    unknown = [name for name in job_names if name not in app_config.job_names]
    if unknown:
        raise UnknownJobError(
            f"unknown job(s): {', '.join(unknown)}; available jobs: "
            + ", ".join(app_config.job_names)
        )
    selected = set(job_names)
    return [job for job in app_config.jobs if job.name in selected]


def _job_message(job: JobConfig, message: str | None = None) -> Message:
    return Message(text=message or job.message, format=job.format, title=job.title)


def send_job(
    app_config: AppConfig,
    job_name: str,
    message: str | None = None,
    *,
    channel: Channel | None = None,
) -> None:
    """Send one job's notification immediately (shared by CLI and HTTP)."""

    job = app_config.get_job(job_name)
    sender = channel if channel is not None else create_channel(job.channel)
    logger.info("Sending job %r via %s channel", job.name, job.channel.type)
    sender.send(_job_message(job, message))
    logger.info("Job %r sent", job.name)


def build_scheduler(
    app_config: AppConfig, job_names: list[str] | None = None
) -> BlockingScheduler:
    jobs = resolve_jobs(app_config, job_names)
    scheduler = BlockingScheduler()

    for job in jobs:
        channel = create_channel(job.channel)  # fail fast on invalid channel options
        trigger = cron_trigger(job)

        def fire(job: JobConfig = job, channel: Channel = channel) -> None:
            try:
                logger.info("Job %r firing", job.name)
                channel.send(_job_message(job))
                logger.info("Job %r sent", job.name)
            except Exception:  # noqa: BLE001 - keep the scheduler alive
                logger.exception("Job %r failed", job.name)

        scheduler.add_job(fire, trigger, id=job.name, name=job.name)
        logger.info(
            "Registered job %r: cron=%r timezone=%s channel=%s",
            job.name,
            job.cron,
            job.timezone,
            job.channel.type,
        )

    return scheduler


def run_scheduler(app_config: AppConfig, job_names: list[str] | None = None) -> None:
    scheduler = build_scheduler(app_config, job_names)
    logger.info("Scheduler started")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped")
