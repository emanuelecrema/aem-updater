"""Pure domain logic: no network, no GUI, no subprocesses."""

from aem_updater.core.instance import AemInstance
from aem_updater.core.version import AemVersion, UpdateStatus, compute_update_status

__all__ = ["AemInstance", "AemVersion", "UpdateStatus", "compute_update_status"]
