from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

from aem_updater.config import load_config
from aem_updater.core.instance import AemInstance
from aem_updater.core.version import AemVersion
from aem_updater.services import update_workflow as workflow_module
from aem_updater.services.sdk_service import SdkCache
from aem_updater.services.update_workflow import UpdateWorkflow
from aem_updater.storage.state_repository import StateRepository

VERSION = AemVersion(2026, 3, 25194)


@dataclass
class RecordingListener:
    answers: dict[str, bool] = field(default_factory=dict)
    stages: list[str] = field(default_factory=list)
    events: list[tuple[str, str]] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)

    def on_stage(self, message: str) -> None:
        self.stages.append(message)

    def on_event(self, level: str, message: str) -> None:
        self.events.append((level, message))

    def on_download_progress(self, downloaded: int, total: int) -> None:
        pass

    def confirm(self, title: str, message: str) -> bool:
        self.questions.append(title)
        return self.answers.get(title, True)


class FakeAemProcess:
    ready = True
    started: list[Path] = []
    stopped = 0

    @classmethod
    def start(cls, jar_path, port, debug_port, status):
        cls.started.append(jar_path)
        return cls()

    def wait_until_ready(self, timeout_seconds, status):
        return self.ready

    def stop(self, timeout_seconds, status):
        FakeAemProcess.stopped += 1


class FakePlaywright:
    def __init__(self, installed: bool) -> None:
        self.installed = installed

    def is_chromium_installed(self) -> bool:
        return self.installed


class FailingDownloader:
    def download(self, version, progress):
        raise AssertionError("the SDK must come from the cache")


class FakeOakJarProvider:
    def __init__(self, jar: Path) -> None:
        self.jar = jar

    def get_jar(self, progress=None, status=None) -> Path:
        return self.jar


@pytest.fixture
def workflow(tmp_path: Path, monkeypatch) -> tuple[UpdateWorkflow, StateRepository]:
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    (cache_dir / f"aem-sdk-quickstart-{VERSION}.jar").write_bytes(b"new jar")
    state = StateRepository(tmp_path / "state.json")
    state.set_cached_sdk_version(VERSION)

    FakeAemProcess.ready = True
    FakeAemProcess.started = []
    FakeAemProcess.stopped = 0
    monkeypatch.setattr(workflow_module, "AemProcess", FakeAemProcess)
    monkeypatch.setattr(workflow_module, "is_port_open", lambda port: False)
    oak_calls: list[tuple[Path, Path]] = []
    monkeypatch.setattr(workflow_module, "run_oak_upgrade", lambda jar, src, dst, out: oak_calls.append((src, dst)))

    monkeypatch.setenv("AEM_DATA_DIR", str(tmp_path / "data"))
    wf = UpdateWorkflow(
        config=load_config(),
        state_repository=state,
        sdk_cache=SdkCache(cache_dir),
        sdk_downloader=FailingDownloader(),
        playwright_env=FakePlaywright(installed=False),
        oak_upgrade_jar_provider=FakeOakJarProvider(tmp_path / "oak-upgrade-2.8.0.jar"),
    )
    wf.oak_calls = oak_calls  # type: ignore[attr-defined]
    return wf, state


def test_successful_update_swaps_folders(workflow, instance: AemInstance, tmp_path: Path):
    wf, _state = workflow
    listener = RecordingListener()

    result = wf.run(instance, VERSION, listener)

    assert result.success, result.message
    assert result.backup_dir is not None and result.backup_dir.exists()
    assert (tmp_path / "author" / "aem-sdk-quickstart.jar").read_bytes() == b"new jar"
    assert not (tmp_path / "author-new").exists()
    assert FakeAemProcess.stopped == 1
    assert wf.oak_calls == [((tmp_path / "author").resolve(), (tmp_path / "author-new").resolve())]
    assert "Oak Upgrade" in listener.questions


def test_skipping_oak_upgrade_is_reported(workflow, instance: AemInstance):
    wf, _state = workflow
    result = wf.run(instance, VERSION, RecordingListener(answers={"Oak Upgrade": False}))

    assert result.success
    assert "Oak Upgrade skipped" in result.message
    assert wf.oak_calls == []


def test_initialization_timeout_keeps_original_instance(workflow, instance: AemInstance, tmp_path: Path):
    wf, _state = workflow
    FakeAemProcess.ready = False

    result = wf.run(instance, VERSION, RecordingListener())

    assert not result.success
    assert (tmp_path / "author" / "aem-author-p4502.jar").exists()
    assert FakeAemProcess.stopped == 1, "the new instance must be stopped even when it did not start"


def test_declining_chromium_install_cancels(workflow, instance: AemInstance):
    wf, state = workflow
    state.clear_cached_sdk_version()  # forces a download

    result = wf.run(instance, VERSION, RecordingListener(answers={"Chromium not found": False}))

    assert not result.success
    assert FakeAemProcess.started == []


def test_port_in_use_requires_confirmation(workflow, instance: AemInstance, monkeypatch):
    wf, _state = workflow
    monkeypatch.setattr(workflow_module, "is_port_open", lambda port: True)

    result = wf.run(instance, VERSION, RecordingListener(answers={"Port in use": False}))

    assert not result.success
    assert "port" in result.message
    assert FakeAemProcess.started == []
