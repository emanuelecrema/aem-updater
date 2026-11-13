"""Thin wrapper around a ``requests`` session with defaults."""

from __future__ import annotations

import requests


class HttpClient:
    def __init__(self, timeout: int, user_agent: str) -> None:
        self._timeout = timeout
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": user_agent})

    def get_text(self, url: str) -> str:
        response = self._session.get(url, timeout=self._timeout)
        response.raise_for_status()
        return response.text

    def close(self) -> None:
        self._session.close()
