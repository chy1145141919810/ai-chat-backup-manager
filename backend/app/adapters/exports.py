"""Safe, read-only access to the data exports people download from the web apps.

An export is untrusted input. Nothing is ever unpacked to disk, so names inside an archive
cannot lead anywhere, and every file is read through a counter that stops at a limit,
whatever size the archive claims.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any, BinaryIO

from app.security import is_sensitive_path

MAX_ENTRY_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 4 * MAX_ENTRY_BYTES
MAX_RATIO = 200  # chat text compresses 5 to 20 times, a zip bomb up to 1000 times
_RATIO_APPLIES_FROM = 16 * 1024 * 1024
_MAX_ENTRIES = 200_000
_MAX_ELEMENT_CHARS = 256 * 1024 * 1024
_CHUNK = 1 << 20

# Large ChatGPT exports are split into conversations-000.json, conversations-001.json, ...
_CONVERSATIONS = re.compile(r"conversations(?:[-_]\d+)?\.json", re.IGNORECASE)
_BAD_ZIP = (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, OSError)


class ExportError(ValueError):
    """The export cannot be used. The text is meant for the user and never quotes content."""


class _Budget:
    def __init__(self) -> None:
        self.left = MAX_TOTAL_BYTES


class _LimitedReader(io.RawIOBase):
    def __init__(self, source: BinaryIO, budget: _Budget) -> None:
        self._source = source
        self._budget = budget
        self._left = MAX_ENTRY_BYTES

    def readable(self) -> bool:
        return True

    def readinto(self, target: Any) -> int:
        try:
            data = self._source.read(len(target))
        except _BAD_ZIP as exc:
            raise ExportError("压缩包已损坏或被加密，无法读取") from exc
        self._left -= len(data)
        self._budget.left -= len(data)
        if self._left < 0 or self._budget.left < 0:
            raise ExportError("导出包解压后超过大小上限，已停止读取")
        target[: len(data)] = data
        return len(data)

    def close(self) -> None:
        self._source.close()
        super().close()


class ExportFile:
    """A `.zip`, or a single file taken out of one. Use as a context manager."""

    def __init__(self, path: Path) -> None:
        if is_sensitive_path(path):
            raise ExportError("该文件名属于凭据文件，已拒绝读取")
        self._path = path
        self._zip: zipfile.ZipFile | None = None
        self._entries: dict[str, zipfile.ZipInfo] = {}
        self._budget = _Budget()
        try:
            with path.open("rb") as handle:
                start = handle.read(4)
            if start[:2] == b"\x1f\x8b":
                raise ExportError("不支持 .tgz，请在导出时选择 .zip 格式")
            if start in (b"PK\x03\x04", b"PK\x05\x06"):
                self._zip = zipfile.ZipFile(path)
                self._entries = self._usable_entries(self._zip)
        except _BAD_ZIP as exc:
            self.close()
            raise ExportError("文件无法读取，或者压缩包已损坏") from exc
        except ExportError:
            self.close()
            raise

    @staticmethod
    def _usable_entries(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
        infos = archive.infolist()
        if len(infos) > _MAX_ENTRIES:
            raise ExportError("压缩包内的文件过多，已拒绝读取")
        usable = {}
        for info in infos:
            name = info.filename.replace("\\", "/")
            if info.is_dir() or name.startswith("/") or ":" in name or ".." in name.split("/"):
                continue
            if not is_sensitive_path(name):
                usable[name] = info
        return usable

    def __enter__(self) -> ExportFile:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        if self._zip is not None:
            self._zip.close()

    @property
    def is_zip(self) -> bool:
        return self._zip is not None

    def names(self) -> list[str]:
        """Files that may be read; a file that is not an archive counts as one entry."""
        return sorted(self._entries) if self.is_zip else [self._path.name]

    def conversation_files(self) -> list[str]:
        """Where ChatGPT and Claude keep their conversations."""
        if not self.is_zip:
            return self.names()
        return [name for name in self.names() if _CONVERSATIONS.fullmatch(name.split("/")[-1])]

    def open(self, name: str) -> BinaryIO:
        if self._zip is None:
            if self._path.stat().st_size > MAX_ENTRY_BYTES:
                raise ExportError("文件超过大小上限，已拒绝读取")
            return io.BufferedReader(_LimitedReader(self._path.open("rb"), self._budget))
        info = self._entries[name]
        if info.file_size > MAX_ENTRY_BYTES:
            raise ExportError("导出包解压后超过大小上限，已拒绝读取")
        if info.file_size > max(_RATIO_APPLIES_FROM, info.compress_size * MAX_RATIO):
            raise ExportError("压缩比异常，可能是恶意压缩包，已拒绝读取")
        try:
            source = self._zip.open(info)
        except _BAD_ZIP as exc:
            raise ExportError("压缩包已损坏或被加密，无法读取") from exc
        return io.BufferedReader(_LimitedReader(source, self._budget))

    def starts_with(self, name: str, char: str) -> bool:
        """Whether the first character of a text file, after any whitespace, is ``char``."""
        with self.open(name) as handle:
            head = handle.read(1024).decode("utf-8-sig", "ignore")
        return head.lstrip().startswith(char)

    def records(self, name: str, *, key: str | None = None) -> Iterator[Any]:
        """Stream the elements of a JSON array, so only one is in memory at a time.

        With ``key``, the array is the value of that key in an object.
        """
        with self.open(name) as handle:
            array = _JsonArray(handle)
            if key is not None:
                array.enter(key)
            yield from array


class _JsonArray:
    def __init__(self, handle: BinaryIO) -> None:
        self._text = io.TextIOWrapper(handle, encoding="utf-8-sig", errors="replace")
        self._buffer = ""
        self._pos = 0
        self._eof = False

    def _fill(self, size: int = _CHUNK) -> None:
        data = self._text.read(size)
        self._eof = not data
        self._buffer = self._buffer[self._pos :] + data
        self._pos = 0

    def _next_char(self) -> str:
        """Skip whitespace and return the next character, or "" at the end."""
        while True:
            while self._pos < len(self._buffer):
                char = self._buffer[self._pos]
                if not char.isspace():
                    return char
                self._pos += 1
            if self._eof:
                return ""
            self._fill()

    def _element(self) -> Any:
        decoder = json.JSONDecoder()
        size = _CHUNK
        while True:
            try:
                value, end = decoder.raw_decode(self._buffer, self._pos)
                if end < len(self._buffer) or self._eof:
                    self._pos = end
                    return value
            except RecursionError as exc:
                raise ExportError("JSON 嵌套过深，无法读取") from exc
            except ValueError as exc:
                # Either broken or not read far enough yet.
                if self._eof or len(self._buffer) - self._pos > _MAX_ELEMENT_CHARS:
                    raise ExportError("JSON 内容不完整或已损坏") from exc
            self._fill(size)
            size *= 2

    def enter(self, key: str) -> None:
        """Move to the value of ``key`` in an object."""
        found = self._next_char() == "{"
        while found:
            self._pos += 1
            if self._next_char() != '"':
                break
            name = self._element()
            if self._next_char() != ":":
                break
            self._pos += 1
            self._next_char()
            if name == key:
                return
            self._element()
            found = self._next_char() == ","
        raise ExportError("文件不是预期的 JSON 结构")

    def __iter__(self) -> Iterator[Any]:
        if self._next_char() != "[":
            raise ExportError("文件不是预期的 JSON 列表")
        self._pos += 1
        if self._next_char() == "]":
            return
        while True:
            self._next_char()
            yield self._element()
            separator = self._next_char()
            self._pos += 1
            if separator == "]":
                return
            if separator != ",":
                raise ExportError("JSON 内容不完整或已损坏")
