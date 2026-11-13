"""AEM as a Cloud Service SDK version handling.

SDK versions look like ``2026.3.24893`` (``<year>.<month>.<maintenance>``),
sometimes followed by a build suffix (``2026.3.24893.20260310T181734Z-260300``).
The ``<year>.<month>`` part is the *feature train*; the last number is the
*maintenance release*, which grows monotonically across feature trains.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

_VERSION_RE = re.compile(r"(?<![\d.])(\d{4})\.(\d{1,2})\.(\d+)(?!\d)")


@dataclass(frozen=True, order=True)
class AemVersion:
    year: int
    month: int
    maintenance: int

    @classmethod
    def parse(cls, text: str | None) -> AemVersion | None:
        """Extract the first ``YYYY.M.N`` version found in ``text``."""
        if not text:
            return None
        match = _VERSION_RE.search(text)
        if match is None:
            return None
        year, month, maintenance = (int(group) for group in match.groups())
        return cls(year, month, maintenance)

    @property
    def feature_train(self) -> str:
        return f"{self.year}.{self.month}"

    def __str__(self) -> str:
        return f"{self.year}.{self.month}.{self.maintenance}"


class UpdateStatus(str, Enum):
    UP_TO_DATE = "Yes"
    OUTDATED = "No"
    UNKNOWN = "Unknown"


def compute_update_status(
    local: AemVersion | None,
    latest: AemVersion | None,
) -> UpdateStatus:
    """Compare a local instance version with the latest available release.

    An instance that is *newer* than the latest verified release (e.g. a
    pre-release build) is considered up to date: updating it would be a
    downgrade.
    """
    if local is None or latest is None:
        return UpdateStatus.UNKNOWN
    return UpdateStatus.UP_TO_DATE if local >= latest else UpdateStatus.OUTDATED
