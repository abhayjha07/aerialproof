"""Per-process admission control for expensive API routes."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import HTTPException, Request
from fastapi.routing import APIRoute


def unavailable(code: str, reason: str) -> HTTPException:
    return HTTPException(
        status_code=503, detail={"code": code, "reason": reason}, headers={"Retry-After": "1"}
    )


class WorkCapacity:
    """Bound active requests and the number admitted to wait on the event loop."""

    def __init__(self, workers: int, waiting: int) -> None:
        if workers < 1 or waiting < 0:
            raise ValueError("API workers must be positive and waiting capacity must be nonnegative")
        self._slots = asyncio.Semaphore(workers)
        self._limit = workers + waiting
        self._admitted = 0

    @asynccontextmanager
    async def admit(self) -> AsyncIterator[None]:
        # No await between checking and reserving admission on this app's loop.
        if self._admitted >= self._limit:
            raise unavailable("API_CAPACITY_EXHAUSTED", "Analysis capacity is full. Retry shortly.")
        self._admitted += 1
        try:
            async with self._slots:
                yield
        finally:
            self._admitted -= 1


class BoundedWorkRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def bounded_handler(request: Request):
            # Admit before parsing multipart uploads or allocating their buffers.
            async with request.app.state.work_capacity.admit():
                return await handle(request)

        return bounded_handler
