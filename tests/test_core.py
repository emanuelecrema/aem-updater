from __future__ import annotations

from pathlib import Path

import pytest

from aem_updater.core.instance import AemInstance
from aem_updater.core.properties import find_property_line, parse_properties, upsert_property_line
from aem_updater.core.version import AemVersion, UpdateStatus, compute_update_status

# -- AemVersion ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026.3.24893", AemVersion(2026, 3, 24893)),
        ("2026.10.0", AemVersion(2026, 10, 0)),
        ("2026.3.24893.20260310T181734Z-260300", AemVersion(2026, 3, 24893)),
        ("AEM SDK v2026.3.25194.20260330T181734Z", AemVersion(2026, 3, 25194)),
        ("Release 25194", None),
        ("6.5.21", None),
        ("", None),
        (None, None),
    ],
)
def test_version_parse(text, expected):
    assert AemVersion.parse(text) == expected


def test_version_str_and_feature_train():
    version = AemVersion(2026, 3, 24893)
    assert str(version) == "2026.3.24893"
    assert version.feature_train == "2026.3"


def test_versions_compare_numerically():
    assert AemVersion(2026, 10, 1) > AemVersion(2026, 9, 99999)
    assert AemVersion(2026, 3, 25194) > AemVersion(2026, 3, 24893)


@pytest.mark.parametrize(
    ("local", "latest", "expected"),
    [
        (AemVersion(2026, 3, 24893), AemVersion(2026, 3, 24893), UpdateStatus.UP_TO_DATE),
        (AemVersion(2026, 3, 24893), AemVersion(2026, 3, 25194), UpdateStatus.OUTDATED),
        (AemVersion(2026, 2, 24000), AemVersion(2026, 3, 25194), UpdateStatus.OUTDATED),
        # A newer local build must not be offered a "downgrade".
        (AemVersion(2026, 4, 26000), AemVersion(2026, 3, 25194), UpdateStatus.UP_TO_DATE),
        (None, AemVersion(2026, 3, 25194), UpdateStatus.UNKNOWN),
        (AemVersion(2026, 3, 25194), None, UpdateStatus.UNKNOWN),
    ],
)
def test_compute_update_status(local, latest, expected):
    assert compute_update_status(local, latest) is expected


# -- AemInstance --------------------------------------------------------------


def test_instance_dir_for_folder(tmp_path: Path):
    assert AemInstance(path=str(tmp_path)).instance_dir == tmp_path.resolve()


def test_instance_dir_for_jar(tmp_path: Path):
    jar = tmp_path / "aem-author-p4502.jar"
    jar.write_bytes(b"")
    assert AemInstance(path=str(jar)).instance_dir == tmp_path.resolve()


def test_instance_dir_for_missing_jar_is_still_its_parent(tmp_path: Path):
    # After an update the quickstart jar is renamed: the configured path no
    # longer exists, but the instance folder must still be found.
    jar = tmp_path / "aem-author-p4502.jar"
    assert AemInstance(path=str(jar)).instance_dir == tmp_path.resolve()


def test_display_name_and_points_to(tmp_path: Path):
    unnamed = AemInstance(path=str(tmp_path / "author"))
    assert unnamed.display_name == "author"
    assert AemInstance(path=str(tmp_path), name="Mine").display_name == "Mine"
    assert unnamed.points_to(tmp_path / "x" / ".." / "author")


# -- properties ---------------------------------------------------------------


def test_parse_properties_handles_java_syntax():
    text = (
        "# comment\n"
        "! another comment\n"
        "\n"
        "plain=value\n"
        "spaced = value with spaces  \n"
        "colon:value\n"
        "whitespace value\n"
        "windows.path=C\\:\\\\aem\\\\secrets\n"
        "multi=first \\\n"
        "      second\n"
        "unicode=caf\\u00e9\n"
        "escaped\\=key=1\n"
    )
    props = parse_properties(text)
    assert props["plain"] == "value"
    assert props["spaced"] == "value with spaces  "
    assert props["colon"] == "value"
    assert props["whitespace"] == "value"
    assert props["windows.path"] == "C:\\aem\\secrets"
    assert props["multi"] == "first second"
    assert props["unicode"] == "café"
    assert props["escaped=key"] == "1"


def test_find_and_upsert_property_line(tmp_path: Path):
    path = tmp_path / "sling.properties"
    path.write_text("# header\na=1\n\nkey=old\nb=2\nkey=duplicate\n", encoding="utf-8")

    assert find_property_line(path, "key") == "key=old"
    upsert_property_line(path, "key", "key=new")

    # Replaced in place, duplicate removed, other lines (blank ones too) preserved.
    assert path.read_text(encoding="utf-8") == "# header\na=1\n\nkey=new\nb=2\n"


def test_upsert_property_line_appends_when_missing(tmp_path: Path):
    path = tmp_path / "conf" / "sling.properties"
    upsert_property_line(path, "key", "key=value")
    assert path.read_text(encoding="utf-8") == "key=value\n"
