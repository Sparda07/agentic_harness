"""API Server: FastAPI on 127.0.0.1:8000. The Studio (127.0.0.1:3000) is the only allowed browser origin.

Every text response (JSON, plain text and the event stream) passes through secrets.redact, so a key that
somehow reached a brief, an error or a log line never leaves the server.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from harness import db, secrets

STUDIO_ORIGINS = ["http://127.0.0.1:3000", "http://localhost:3000"]


class RedactMiddleware:
    """Pure ASGI middleware: buffers JSON and text bodies (fixing Content-Length), redacts stream chunks."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        state = {"mode": "pass", "start": None, "chunks": []}

        async def wrapped(message):
            if message["type"] == "http.response.start":
                headers = {k.lower(): v for k, v in message.get("headers", [])}
                ctype = headers.get(b"content-type", b"").decode("latin-1")
                if ctype.startswith("text/event-stream"):
                    state["mode"] = "stream"
                elif ctype.startswith(("application/json", "text/")):
                    state["mode"], state["start"] = "buffer", message
                    return
                await send(message)
                return
            if message["type"] == "http.response.body":
                if state["mode"] == "buffer":
                    state["chunks"].append(message.get("body", b""))
                    if message.get("more_body"):
                        return
                    body = secrets.redact(b"".join(state["chunks"]).decode("utf-8", "replace")).encode("utf-8")
                    start = state["start"]
                    headers = [(k, v) for k, v in start.get("headers", []) if k.lower() != b"content-length"]
                    headers.append((b"content-length", str(len(body)).encode()))
                    await send({**start, "headers": headers})
                    await send({"type": "http.response.body", "body": body})
                    return
                if state["mode"] == "stream" and message.get("body"):
                    message = {**message, "body": secrets.redact(message["body"].decode("utf-8", "replace")).encode()}
            await send(message)

        await self.app(scope, receive, wrapped)


def field_errors(errors: list[dict]) -> list[dict]:
    out = []
    for e in errors:
        loc = [str(x) for x in e.get("loc", []) if x not in ("body", "query", "path")]
        field = ".".join(x for x in loc if not x.isdigit()) or "body"
        msg = e.get("msg", "invalid value")
        out.append({"field": field, "message": msg})
    return out


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        conn = db.connect()
        db.migrate(conn)
        from harness.brand import profile
        profile.ensure_general(conn)  # posts without a brand
        conn.close()
        yield

    app = FastAPI(title="AI Content Harness", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=STUDIO_ORIGINS, allow_methods=["*"], allow_headers=["*"],
                       expose_headers=["Content-Disposition"])
    app.add_middleware(RedactMiddleware)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        return JSONResponse({"errors": field_errors(exc.errors())}, status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        body = exc.detail if isinstance(exc.detail, dict) else {"detail": exc.detail}
        return JSONResponse(body, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    from harness.api import (routes_brands, routes_campaigns, routes_command, routes_deliverables, routes_jobs,
                             routes_system)
    for module in (routes_brands, routes_campaigns, routes_jobs, routes_deliverables, routes_system, routes_command):
        app.include_router(module.router)
    return app


app = create_app()
