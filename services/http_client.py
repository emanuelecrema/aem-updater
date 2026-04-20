import requests
from requests import Response, Session


class HttpClient:
    def __init__(self, timeout: int, user_agent: str) -> None:
        self._timeout = timeout
        self._session: Session = requests.Session()
        self._session.headers.update({"User-Agent": user_agent})

    def get(self, url: str) -> Response:
        response = self._session.get(url, timeout=self._timeout)
        response.raise_for_status()
        return response

    def close(self) -> None:
        self._session.close()
