"""HTTP access to a provider: one queue per key, spaced by the provider's limit."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import time

import aiohttp

from .providers import Provider


class FeedHttpError(Exception):
    """A request failed or was refused."""

    def __init__(self, message: str, status: int | None = None) -> None:
        """Keep the HTTP status, if there was a response."""
        super().__init__(message)
        self.status = status


class FeedAuthError(FeedHttpError):
    """The provider refused the key."""


@dataclass(slots=True)
class Response:
    """A successful response."""

    body: bytes
    content_type: str


class Pacer:
    """Spacing of the requests of one key, shared by every client of the key.

    Kept outside the client so a reload of the entry does not forget when
    the last request went out.
    """

    def __init__(self) -> None:
        """Start with no request sent."""
        self.lock = asyncio.Lock()
        self.last_request: float | None = None


class FeedClient:
    """Sends every request of one key through a queue.

    Two requests never start closer than ``provider.min_request_interval``,
    whatever asks for them (realtime refresh, static check, ZIP download).
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        provider: Provider,
        api_key: str,
        pacer: Pacer | None = None,
    ) -> None:
        """Set up the client."""
        self._session = session
        self._provider = provider
        self._api_key = api_key
        self._pacer = pacer or Pacer()

    @property
    def provider(self) -> Provider:
        """Return the provider."""
        return self._provider

    async def fetch(self, url: str, time_limit: float = 30) -> Response:
        """Fetch ``url`` with the key, waiting for the provider's interval."""
        async with self._pacer.lock:
            await self._wait_turn()
            try:
                return await self._get(url, time_limit)
            finally:
                self._pacer.last_request = time.monotonic()

    async def _wait_turn(self) -> None:
        if self._pacer.last_request is None:
            return
        interval = self._provider.min_request_interval.total_seconds()
        wait = self._pacer.last_request + interval - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)

    async def _get(self, url: str, time_limit: float) -> Response:
        headers = {self._provider.api_key_header: self._api_key}
        try:
            async with self._session.get(
                url, headers=headers, timeout=aiohttp.ClientTimeout(total=time_limit)
            ) as response:
                body = await response.read()
                content_type = response.headers.get("Content-Type", "")
                status = response.status
        except (TimeoutError, aiohttp.ClientError) as err:
            raise FeedHttpError(f"Request failed: {err!r}") from err
        if status in (401, 403):
            raise FeedAuthError(f"HTTP {status}", status)
        if status != 200:
            raise FeedHttpError(f"HTTP {status}", status)
        if "text/html" in content_type.lower() or body.lstrip()[:5].lower() in (
            b"<html",
            b"<!doc",
        ):
            # The provider's firewall answers with an HTML page and status 200.
            raise FeedAuthError("HTML page instead of the file", status)
        return Response(body=body, content_type=content_type)
