"""Refuse request bodies that carry non-finite JSON literals.

Python's ``json.loads`` accepts bare ``NaN`` / ``Infinity`` / ``-Infinity``, which are not
valid JSON. Such a body either reaches a model as a non-finite float — stored, computed with
and displayed as a number that is not a number — or fails field validation and then breaks
the framework's 422 renderer, which reports a client error as a 500.
"""
from __future__ import annotations

import json
from typing import Any

from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_MAX_INSPECT_BYTES = 2 * 1024 * 1024


class _NonFiniteLiteral(ValueError):
    pass


def _reject_constant(token: str) -> Any:
    raise _NonFiniteLiteral(token)


class NonFiniteJsonGuard:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return

        content_type = ""
        content_length = 0
        for key, value in scope.get("headers", []):
            if key == b"content-type":
                content_type = value.decode("latin-1").lower()
            elif key == b"content-length":
                try:
                    content_length = int(value)
                except ValueError:
                    content_length = 0
        if "application/json" not in content_type or content_length > _MAX_INSPECT_BYTES:
            await self.app(scope, receive, send)
            return

        chunks: list[bytes] = []
        total = 0
        complete = False
        while not complete:
            message = await receive()
            if message["type"] != "http.request":
                return
            chunk = message.get("body", b"")
            chunks.append(chunk)
            total += len(chunk)
            complete = not message.get("more_body", False)
            if total > _MAX_INSPECT_BYTES and not complete:
                break

        if not complete:
            # An undeclared body larger than the cap is forwarded unbuffered rather than
            # held in memory; the routers validate it as before.
            pending = list(chunks)

            async def stream() -> Message:
                if pending:
                    return {"type": "http.request", "body": pending.pop(0), "more_body": True}
                return await receive()

            await self.app(scope, stream, send)
            return

        body = b"".join(chunks)
        try:
            json.loads(body, parse_constant=_reject_constant)
        except _NonFiniteLiteral as exc:
            response = JSONResponse(
                status_code=422,
                content={
                    "detail": (
                        f"Request body contains the non-finite number {exc.args[0]}, "
                        "which is not valid JSON"
                    )
                },
            )
            await response(scope, receive, send)
            return
        except (json.JSONDecodeError, UnicodeDecodeError):
            # Malformed JSON is the router's own 422 to report.
            pass

        async def replay() -> Message:
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)
