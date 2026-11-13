from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from aem_updater.core.instance import AemInstance
from aem_updater.core.version import AemVersion, UpdateStatus
from aem_updater.services.local_instance_service import LocalInstanceService
from aem_updater.services.release_service import (
    AdobeReleaseService,
    ReleaseCheckError,
    parse_feature_release,
    parse_maintenance_number,
)
from aem_updater.services.sdk_service import QUICKSTART_JAR_NAME, SdkCache, is_main_sdk_archive
from aem_updater.services.version_checker import VersionChecker
from aem_updater.storage.state_repository import StateRepository
from tests.conftest import write_sling_properties

FEATURE_HTML = "<html><body><h1>Release notes</h1><p>Release 2026.10.0 is out</p></body></html>"
MAINTENANCE_HTML = "<html><body><h2>Release 29251</h2><p>Release 29000</p></body></html>"


class FakeHttpClient:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages

    def get_text(self, url: str) -> str:
        return self.pages[url]


# -- release notes --------------------------------------------------------------


def test_parse_release_notes():
    assert parse_feature_release(FEATURE_HTML) == AemVersion(2026, 10, 0)
    assert parse_maintenance_number(MAINTENANCE_HTML) == 29251
    assert parse_feature_release("<p>nothing</p>") is None
    assert parse_maintenance_number("<p>nothing</p>") is None


def test_fetch_latest_version_combines_feature_and_maintenance():
    service = AdobeReleaseService(FakeHttpClient({"f": FEATURE_HTML, "m": MAINTENANCE_HTML}), "f", "m")
    assert service.fetch_latest_version() == AemVersion(2026, 10, 29251)


def test_fetch_latest_version_reports_missing_data():
    service = AdobeReleaseService(FakeHttpClient({"f": FEATURE_HTML, "m": "<p/>"}), "f", "m")
    with pytest.raises(ReleaseCheckError, match="maintenance"):
        service.fetch_latest_version()


def test_version_checker_clears_cache_only_when_version_changes(tmp_path: Path):
    state = StateRepository(tmp_path / "state.json")
    cache = SdkCache(tmp_path / "cache")
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "old.zip").write_bytes(b"")
    service = AdobeReleaseService(FakeHttpClient({"f": FEATURE_HTML, "m": MAINTENANCE_HTML}), "f", "m")
    checker = VersionChecker(service, state, cache)

    state.set_latest_verified(AemVersion(2026, 10, 29251))
    state.set_cached_sdk_version(AemVersion(2026, 10, 29251))
    checker.check()
    assert (tmp_path / "cache" / "old.zip").exists()
    assert state.get_cached_sdk_version() is not None

    state.set_latest_verified(AemVersion(2026, 9, 28000))
    assert checker.check() == AemVersion(2026, 10, 29251)
    assert not (tmp_path / "cache" / "old.zip").exists()
    assert state.get_cached_sdk_version() is None
    assert state.get_latest_verified() == AemVersion(2026, 10, 29251)


# -- local instances -------------------------------------------------------------


def test_read_version_prefers_aem_like_values(tmp_path: Path):
    write_sling_properties(tmp_path, "org.osgi.framework.version=1.10\naem.version=2026.3.24893\n")
    instance = AemInstance(path=str(tmp_path))
    service = LocalInstanceService()

    assert service.read_version(instance) == "2026.3.24893"
    info = service.inspect(instance, AemVersion(2026, 3, 25194))
    assert info.detected and info.can_update
    assert info.update_status is UpdateStatus.OUTDATED


def test_inspect_missing_instance(tmp_path: Path):
    info = LocalInstanceService().inspect(AemInstance(path=str(tmp_path / "nope")), AemVersion(2026, 3, 1))
    assert not info.detected
    assert info.update_status is UpdateStatus.UNKNOWN
    assert not info.can_update


# -- SDK cache -----------------------------------------------------------------------


def _make_sdk_zip(directory: Path, version: str) -> Path:
    archive = directory / f"aem-sdk-{version}.20260330T181734Z-260300.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(f"aem-sdk-quickstart-{version}.jar", b"x" * 100)
        zf.writestr(f"aem-sdk-dispatcher-tools-2.0-{version}-unix.sh", b"tools")
    return archive


def test_is_main_sdk_archive():
    assert is_main_sdk_archive("aem-sdk-2026.3.25194.20260330T181734Z-260300.zip")
    assert not is_main_sdk_archive("aem-sdk-dispatcher-tools-2.0.235-windows.zip")


def test_cache_finds_and_extracts_matching_archive(tmp_path: Path):
    _make_sdk_zip(tmp_path, "2026.3.25194")
    cache = SdkCache(tmp_path)

    assert cache.find_jar(AemVersion(2026, 3, 1)) is None
    jar = cache.find_jar(AemVersion(2026, 3, 25194))
    assert jar == (tmp_path / QUICKSTART_JAR_NAME).resolve()
    assert jar.read_bytes() == b"x" * 100


def test_cache_rejects_path_traversal(tmp_path: Path):
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    archive = cache_dir / "aem-sdk-2026.3.1.evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../cache-evil/aem-sdk-quickstart.jar", b"evil")

    with pytest.raises(RuntimeError, match="Unsafe path"):
        SdkCache(cache_dir).materialize(archive, AemVersion(2026, 3, 1))
    assert not (tmp_path / "cache-evil").exists()
