import re
from typing import Optional

from bs4 import BeautifulSoup

from models.release import Release

# AEM Cloud feature releases follow the pattern YYYY.M.0 (e.g. 2026.3.0)
_FEATURE_VERSION_RE = re.compile(r"\b(\d{4}\.\d+\.\d+)\b")

# AEM Cloud maintenance releases follow the pattern "Release NNNNN" (e.g. Release 25194)
_MAINTENANCE_VERSION_RE = re.compile(r"\bRelease\s+(\d{4,6})\b")


class ReleaseParser:
    def parse(self, html: str, source_url: str) -> Optional[Release]:
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(separator=" ")
        match = _FEATURE_VERSION_RE.search(text)
        if not match:
            return None
        return Release(version=match.group(1), url=source_url)

    def parse_maintenance(self, html: str, source_url: str) -> Optional[Release]:
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(separator=" ")
        match = _MAINTENANCE_VERSION_RE.search(text)
        if not match:
            return None
        return Release(version=match.group(1), url=source_url)
