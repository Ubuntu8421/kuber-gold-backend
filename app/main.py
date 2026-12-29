"""FastAPI entry point. This is a simulated financial backend, not a payments API."""
import asyncio
from contextlib import asynccontextmanager
from datetime import date
import logging
import os
from typing import Annotated, Literal

from fastapi import FastAPI, Header, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.calendar import now_utc
from app.money import DomainError
from app.pricing import PriceSource
from app.router import GeminiRouter
from app.service import GoldService
from app.store import Store

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("gold.scheduler")
User = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]
Token = Annotated[str, Path(min_length=32, max_length=32, pattern=r"^[a-f0-9]+$")]


class ChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class ConfirmBody(BaseModel):
    proposal_id: str = Field(min_length=32, max_length=32, pattern=r"^[a-f0-9]+$")


class ControlBody(BaseModel):
    action: Literal["pause", "cancel", "resume"]


class TickBody(BaseModel):
    as_of: date | None = None


def create_app(db_path=None, prices=None, llm=None, clock=now_utc, scheduler=None, demo=None):
    service = GoldService(Store(db_path or os.getenv("DB_PATH", "data/gold.sqlite3")),
                          prices or PriceSource.from_env(), llm or GeminiRouter.from_env(), clock)
    scheduler = os.getenv("SCHEDULER_ENABLED", "1") == "1" if scheduler is None else scheduler
    demo = os.getenv("DEMO_MODE", "0") == "1" if demo is None else demo

    async def run_scheduler():
        while True:
            try:
                await run_in_threadpool(service.run_due)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Scheduler tick failed; will retry")
            await asyncio.sleep(15)

    @asynccontextmanager
    async def lifespan(_):
        task = asyncio.create_task(run_scheduler()) if scheduler else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    api = FastAPI(title="Digital Gold Conversation API", version="1.0.0", lifespan=lifespan,
                  description="Simulated purchases only. User IDs are demo identifiers, not authentication. Financial mutations require explicit confirmation and idempotency keys.")
    api.state.service = service

    @api.exception_handler(DomainError)
    async def on_domain_error(_: Request, exc: DomainError):
        return JSONResponse(status_code=exc.status, content={"error": exc.code, "message": exc.message})

    @api.get("/health")
    def health():
        return {"status": "ok", "simulated": True, "gemini_configured": bool(getattr(service.llm, "key", None)),
                "price_source": "http" if getattr(service.prices, "url", None) else "configured_demo",
                "scheduler_enabled": scheduler, "demo_tick_enabled": demo}

    @api.post("/users/{user_id}/chat")
    def chat(user_id: User, body: ChatBody, idempotency_key: Key):
        return service.chat(user_id, idempotency_key, body.message)

    @api.post("/users/{user_id}/confirm")
    def confirm(user_id: User, body: ConfirmBody, idempotency_key: Key):
        return service.confirm(user_id, idempotency_key, body.proposal_id)

    @api.post("/users/{user_id}/sips/{sip_id}/control")
    def control(user_id: User, sip_id: Token, body: ControlBody, idempotency_key: Key):
        return service.control(user_id, idempotency_key, sip_id, body.action)

    @api.get("/users/{user_id}/ledger")
    def ledger(user_id: User):
        return {"transactions": service.ledger(user_id)}

    @api.get("/users/{user_id}/sips")
    def sips(user_id: User):
        return {"sips": service.sips(user_id)}

    @api.get("/users/{user_id}/audit")
    def trace(user_id: User):
        return {"events": service.trace(user_id)}

    @api.post("/demo/tick")
    def tick(body: TickBody):
        if not demo:
            raise DomainError("demo_disabled", "Manual time advancement is disabled.", 403)
        if body.as_of and body.as_of > service.today().replace(year=service.today().year + 1, day=1):
            raise DomainError("demo_date_limit", "Choose a date within the demo horizon.")
        return service.run_due(body.as_of)

    return api


app = create_app()
