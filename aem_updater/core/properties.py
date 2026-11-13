"""Minimal reader/writer for Java ``.properties`` files (e.g. ``sling.properties``).

Values are unescaped following the Java rules, so Windows paths written as
``C\\:\\\\aem\\\\secrets`` are read back as ``C:\\aem\\secrets``.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

_SEPARATORS = "=:"
_WHITESPACE = " \t\f"
_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "f": "\f"}


def read_properties(path: Path) -> dict[str, str]:
    """Parse a properties file. Returns an empty dict if it is missing or unreadable."""
    text = _read_text(path)
    if text is None:
        return {}
    return parse_properties(text)


def parse_properties(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in _logical_lines(text):
        raw_key, raw_value = _split_key_value(line)
        result[_unescape(raw_key)] = _unescape(raw_value)
    return result


def find_property_line(path: Path, key: str) -> str | None:
    """Return the raw (still escaped) line that defines ``key``, if any."""
    text = _read_text(path)
    if text is None:
        return None
    for line in text.splitlines():
        if _line_key(line) == key:
            return line.strip()
    return None


def upsert_property_line(path: Path, key: str, property_line: str) -> None:
    """Replace the line defining ``key`` (dropping duplicates) or append it."""
    text = _read_text(path) or ""
    output: list[str] = []
    replaced = False
    for line in text.splitlines():
        if _line_key(line) == key:
            if not replaced:
                output.append(property_line)
                replaced = True
            continue
        output.append(line)
    if not replaced:
        output.append(property_line)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(output) + "\n", encoding="utf-8")


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _is_comment_or_blank(stripped: str) -> bool:
    return not stripped or stripped[0] in "#!"


def _ends_with_continuation(line: str) -> bool:
    trailing_backslashes = len(line) - len(line.rstrip("\\"))
    return trailing_backslashes % 2 == 1


def _logical_lines(text: str) -> Iterator[str]:
    buffer: str | None = None
    for physical in text.splitlines():
        stripped = physical.lstrip(_WHITESPACE)
        if buffer is None and _is_comment_or_blank(stripped):
            continue
        if _ends_with_continuation(stripped):
            buffer = (buffer or "") + stripped[:-1]
            continue
        yield (buffer or "") + stripped
        buffer = None
    if buffer is not None:
        yield buffer


def _split_key_value(line: str) -> tuple[str, str]:
    index = 0
    length = len(line)
    while index < length:
        char = line[index]
        if char == "\\":
            index += 2
            continue
        if char in _SEPARATORS or char in _WHITESPACE:
            break
        index += 1
    key = line[:index]

    rest = line[index:].lstrip(_WHITESPACE)
    if rest and rest[0] in _SEPARATORS:
        rest = rest[1:].lstrip(_WHITESPACE)
    return key, rest


def _line_key(line: str) -> str | None:
    stripped = line.lstrip(_WHITESPACE)
    if _is_comment_or_blank(stripped):
        return None
    return _unescape(_split_key_value(stripped)[0])


def _unescape(value: str) -> str:
    if "\\" not in value:
        return value
    chars: list[str] = []
    index = 0
    length = len(value)
    while index < length:
        char = value[index]
        if char != "\\" or index + 1 >= length:
            chars.append(char)
            index += 1
            continue
        escaped = value[index + 1]
        if escaped == "u" and index + 6 <= length:
            try:
                chars.append(chr(int(value[index + 2 : index + 6], 16)))
                index += 6
                continue
            except ValueError:
                pass
        chars.append(_ESCAPES.get(escaped, escaped))
        index += 2
    return "".join(chars)
