"""oak-upgrade jar provider against a local fake Maven repository."""

from __future__ import annotations

import hashlib
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from aem_updater.services.oak_upgrade_jar import (
    OakUpgradeJarError,
    OakUpgradeJarProvider,
    latest_release_from_metadata,
)

BASE = "/maven2/org/apache/jackrabbit/oak-upgrade"


def _metadata(release: str, versions: list[str]) -> str:
    items = "".join(f"<version>{v}</version>" for v in versions)
    return (
        "<metadata><groupId>org.apache.jackrabbit</groupId><artifactId>oak-upgrade</artifactId>"
        f"<versioning><latest>{release}</latest><release>{release}</release>"
        f"<versions>{items}</versions></versioning></metadata>"
    )


class FakeRepo:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.requests: list[str] = []

    def publish(self, version: str, content: bytes, sha1: str | None = None) -> None:
        name = f"oak-upgrade-{version}.jar"
        self.files[f"{BASE}/{version}/{name}"] = content
        self.files[f"{BASE}/{version}/{name}.sha1"] = (sha1 or hashlib.sha1(content).hexdigest()).encode()

    def set_release(self, release: str, versions: list[str]) -> None:
        self.files[f"{BASE}/maven-metadata.xml"] = _metadata(release, versions).encode()


@pytest.fixture
def repo():
    fake = FakeRepo()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server API
            fake.requests.append(self.path)
            body = fake.files.get(self.path)
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    fake.url = f"http://127.0.0.1:{server.server_address[1]}/maven2"
    yield fake
    server.shutdown()


def _provider(repo_url: str, cache_dir: Path, pinned: str | None = None) -> OakUpgradeJarProvider:
    return OakUpgradeJarProvider(cache_dir, repo_url, timeout_seconds=5, user_agent="test", pinned_version=pinned)


def test_latest_release_uses_numeric_ordering():
    xml = _metadata("1.10.0", ["1.9.0", "1.10.0", "2.0-SNAPSHOT"])
    assert latest_release_from_metadata(xml) == "1.10.0"
    assert latest_release_from_metadata(_metadata("", ["1.9.0", "2.2.0", "2.10.0"])) == "2.10.0"


def test_downloads_latest_and_removes_old_versions(repo, tmp_path: Path):
    cache = tmp_path / "oak"
    cache.mkdir()
    (cache / "oak-upgrade-1.92.0.jar").write_bytes(b"old")
    repo.publish("2.8.0", b"new jar")
    repo.set_release("2.8.0", ["1.92.0", "2.8.0"])
    progress: list[tuple[int, int]] = []

    jar = _provider(repo.url, cache).get_jar(lambda done, total: progress.append((done, total)))

    assert jar == cache / "oak-upgrade-2.8.0.jar"
    assert jar.read_bytes() == b"new jar"
    assert sorted(p.name for p in cache.iterdir()) == ["oak-upgrade-2.8.0.jar"]
    assert progress[-1] == (7, 7)


def test_cached_latest_is_not_downloaded_again(repo, tmp_path: Path):
    cache = tmp_path / "oak"
    cache.mkdir()
    (cache / "oak-upgrade-2.8.0.jar").write_bytes(b"cached")
    repo.set_release("2.8.0", ["2.8.0"])

    jar = _provider(repo.url, cache).get_jar()

    assert jar.read_bytes() == b"cached"
    assert not any(path.endswith(".jar") for path in repo.requests)


def test_checksum_mismatch_keeps_cache_clean(repo, tmp_path: Path):
    cache = tmp_path / "oak"
    repo.publish("2.8.0", b"tampered", sha1="0" * 40)
    repo.set_release("2.8.0", ["2.8.0"])

    with pytest.raises(OakUpgradeJarError, match="Checksum"):
        _provider(repo.url, cache).get_jar()
    assert list(cache.iterdir()) == []


def test_offline_falls_back_to_cached_jar(tmp_path: Path):
    cache = tmp_path / "oak"
    cache.mkdir()
    (cache / "oak-upgrade-1.92.0.jar").write_bytes(b"cached")
    unreachable = "http://127.0.0.1:9/maven2"

    assert _provider(unreachable, cache).get_jar() == cache / "oak-upgrade-1.92.0.jar"


def test_offline_without_cache_fails(tmp_path: Path):
    with pytest.raises(OakUpgradeJarError, match="no jar is cached"):
        _provider("http://127.0.0.1:9/maven2", tmp_path / "oak").get_jar()


def test_pinned_version_skips_metadata(repo, tmp_path: Path):
    repo.publish("1.92.0", b"pinned")

    jar = _provider(repo.url, tmp_path / "oak", pinned="1.92.0").get_jar()

    assert jar.read_bytes() == b"pinned"
    assert f"{BASE}/maven-metadata.xml" not in repo.requests
