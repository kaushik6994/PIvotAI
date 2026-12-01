"""Bound request bodies before multipart parsers can spool untrusted uploads."""
from __future__ import annotations

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .extraction import MAX_UPLOAD_BYTES

UPLOAD_PATHS = frozenset({"/api/documents/upload", "/api/policy/preview-upload"})


class RequestBodyLimitMiddleware:
    """Enforce the limit on actual bytes, including chunked HTTP requests.

    A bounded in-memory buffer lets us return a clean 413 before invoking the
    application or multipart parser. Content-Length alone is not a size limit.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        maximum = MAX_UPLOAD_BYTES + 64_000 if scope["path"] in UPLOAD_PATHS else 1_500_000
        headers = dict(scope.get("headers", []))
        declared = headers.get(b"content-length")
        if declared is not None:
            try:
                length = int(declared)
            except ValueError:
                length = -1
            if length < 0:
                await JSONResponse({"detail": "Invalid request length."}, status_code=400)(scope, receive, send)
                return
            if length > maximum:
                await self.reject(scope, receive, send)
                return

        messages: list[Message] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            size += len(message.get("body", b""))
            if size > maximum:
                await self.reject(scope, receive, send)
                return
            messages.append(message)
            if not message.get("more_body", False):
                break

        iterator = iter(messages)

        async def replay() -> Message:
            try:
                return next(iterator)
            except StopIteration:
                return await receive()

        await self.app(scope, replay, send)

    @staticmethod
    async def reject(scope: Scope, receive: Receive, send: Send) -> None:
        detail = "The upload exceeds the 15 MB file-size limit." if scope["path"] in UPLOAD_PATHS else "The request body is too large. Document text is limited to 200,000 characters."
        response = JSONResponse({"detail": detail}, status_code=413, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
        await response(scope, receive, send)
