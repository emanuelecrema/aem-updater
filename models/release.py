from dataclasses import dataclass
from typing import Optional


@dataclass
class Release:
    version: str
    url: Optional[str] = None
