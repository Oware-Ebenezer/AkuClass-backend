"""Wraps every request: a reference (contract §3.7), one log line, and a safe answer when something breaks."""

import logging
import time
from uuid import uuid4

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response
from app.models import AuditOutcome

log = logging.getLogger("akuclass")


class RequestReference:
    """Outermost, so that every answer carries X-Request-ID, including those of the CORS layer."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        # Always our own value: one sent by the caller could be repeated or forged.
        request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        started, status = time.perf_counter(), 500

        async def send_with_reference(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                # Answers hold tokens and personal data: nothing may stay behind on a shared computer.
                headers.setdefault("Cache-Control", "no-store")
            await send(message)

        try:
            await self.app(scope, receive, send_with_reference)
        finally:
            # The path only. A query string can hold a student's name. %r stops line breaks from faking entries.
            ms = (time.perf_counter() - started) * 1000
            log.info("%s %r %s %.0fms %s", scope["method"], scope["path"], status, ms, request_id)


class UnexpectedErrors:
    """Inside the CORS layer. Otherwise the browser hides a 500 from the web app, and it looks like no connection."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def track(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, track)
        except Exception:
            log.exception("Unexpected error %s", scope["state"]["request_id"])
            if trail := scope["state"].get("trail"):
                engine = scope["app"].state.engine
                await run_in_threadpool(trail.record_problem, engine, AuditOutcome.FAILED, "INTERNAL_ERROR")
            if started:  # too late to answer differently
                raise
            answer = error_response(500, "INTERNAL_ERROR", "Something went wrong on our side. Please try again.")
            await answer(scope, receive, send)
