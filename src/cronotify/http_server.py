"""HTTP API for manual notification."""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .channels import ChannelError, build_channels
from .config import AmbiguousJobError, AppConfig, UnknownJobError
from .scheduler import send_job

logger = logging.getLogger(__name__)


class NotifyRequest(BaseModel):
    job: str | None = None
    message: str | None = None


class NotifyResponse(BaseModel):
    ok: bool
    job: str
    message: str


def create_app(app_config: AppConfig) -> FastAPI:
    channels = build_channels(app_config)  # fail fast on invalid channel options

    app = FastAPI(title="cronotify", version="0.2.0", description="定时通知服务")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/notify", response_model=NotifyResponse)
    def notify(payload: NotifyRequest | None = None) -> NotifyResponse:
        request = payload or NotifyRequest()

        try:
            job = app_config.resolve_job(request.job)
        except UnknownJobError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except AmbiguousJobError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            send_job(app_config, job.name, message=request.message, channel=channels[job.name])
        except ChannelError as exc:
            logger.exception("Failed to send job %r via HTTP", job.name)
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        return NotifyResponse(ok=True, job=job.name, message=request.message or job.message)

    return app


def run_server(app_config: AppConfig, host: str = "0.0.0.0", port: int = 8000) -> None:
    import uvicorn

    uvicorn.run(create_app(app_config), host=host, port=port)
