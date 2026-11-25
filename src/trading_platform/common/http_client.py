"""Shared HTTP client helpers to avoid repeated OpenSSL CA bundle parsing on Windows."""

from __future__ import annotations

import functools
import ssl
from typing import Any

import httpx


@functools.lru_cache(maxsize=1)
def get_shared_ssl_context() -> ssl.SSLContext:
    """Create and cache httpx's verified default SSLContext once per process."""
    return httpx.create_ssl_context()


def make_async_client(**kwargs: Any) -> httpx.AsyncClient:
    """Instantiate an httpx.AsyncClient reusing the process-cached verified SSL context."""
    kwargs.setdefault("verify", get_shared_ssl_context())
    return httpx.AsyncClient(**kwargs)
