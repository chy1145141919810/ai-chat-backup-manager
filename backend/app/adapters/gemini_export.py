"""Gemini chats from Google Takeout (`My Activity`, as JSON or HTML).

Takeout exports a log of single exchanges, not conversations. Exchanges are put together
only when an entry links to the chat it belongs to. Otherwise each one becomes a
conversation of its own: guessing from the time of day would mix up topics, and would give
other results once Google removes old activity from later exports.

Takeout translates file names and dates into the account's language, so files are
recognised by their content.
"""

from __future__ import annotations

import codecs
import hashlib
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any, BinaryIO

from app.adapters.base import CanonicalAttachment, CanonicalConversation, ScanWarning
from app.adapters.exports import ExportError, ExportFile
from app.adapters.html_text import MarkdownWriter, html_to_markdown
from app.adapters.local_files import (
    MessageLog,
    as_dict,
    as_list,
    clean_text,
    make_title,
    optional_text,
    parse_time,
)
from app.security import is_sensitive_path

_PRODUCT = re.compile(r"gemini|\bbard\b", re.IGNORECASE)
_CHAT_URL = re.compile(
    r"https://(?:gemini|bard)\.google\.com/(?:u/\d+/)?(?:app|chat|gem/[^/?#]+)/(?:c/)?([\w-]{8,})"
)
_PROMPTED = re.compile(r"^\s*Prompted\s+")
_OTHER_ACTIVITY = re.compile(
    r"^\s*(?:Used|Opened|Visited|Viewed|Cleared|Gave|Selected|Created|Branched)\s"
)
# The entry of a canvas holds its whole text, which appears nowhere else in the export.
_CREATED = re.compile(r"^\s*Created\s")
# Notes that Google adds below a prompt. A file name follows a dash.
_NOTE = re.compile(r"(?:Attached \d+ files?|\d+ generated \w+|Audio included)\.?", re.IGNORECASE)
_FILE_NOTE = re.compile(r"-\s+(.*)")
_HTML_MARKER = b"outer-cell"
_CHUNK = 1 << 18


@dataclass
class Exchange:
    prompt: str
    reply: str
    at: datetime | None
    time_text: str = ""
    chat_id: str | None = None
    files: list[str] = field(default_factory=list)
    # The prompt together with the notes, as earlier versions stored it. Ids depend on it.
    raw_prompt: str | None = None

    def key(self) -> str:
        """The same for JSON and HTML, although HTML has no fractions of a second."""
        moment = self.at.replace(microsecond=0).isoformat() if self.at else self.time_text
        text = moment + "\n" + "".join((self.raw_prompt or self.prompt).split())
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


# --- Finding the activity -------------------------------------------------------------


def activity_files(export: ExportFile) -> list[str]:
    """The files that hold Gemini activity, JSON if there is a choice."""
    names = export.names()
    if export.is_zip:
        names = [name for name in names if name.lower().endswith((".json", ".html", ".htm"))]
        # Folders keep the name "Gemini" in every language.
        names = [name for name in names if _PRODUCT.search(name)] or names
    as_json = [name for name in names if _is_activity_json(export, name)]
    return as_json or [name for name in names if _is_activity_html(export, name)]


def _is_activity_json(export: ExportFile, name: str) -> bool:
    if not export.starts_with(name, "["):
        return False
    try:
        for index, record in enumerate(export.records(name)):
            if is_activity(record):
                return True
            if index >= 20:
                break
    except ExportError:
        pass
    return False


def _is_activity_html(export: ExportFile, name: str) -> bool:
    if not export.starts_with(name, "<"):
        return False
    # The style sheet comes first and can be long.
    with export.open(name) as handle:
        return _HTML_MARKER in handle.read(4 * 1024 * 1024)


def is_activity(record: Any) -> bool:
    record = as_dict(record)
    return "time" in record and "title" in record and ("header" in record or "products" in record)


# --- Conversations --------------------------------------------------------------------


def parse_activity(export: ExportFile) -> Iterator[CanonicalConversation | ScanWarning]:
    files = activity_files(export)
    if not files:
        raise ExportError("没有找到 Gemini 活动记录（MyActivity.json 或 MyActivity.html）")
    chats: dict[str, list[Exchange]] = {}
    unreadable = undated = 0
    failure: ExportError | None = None
    for name in files:
        try:
            for exchange in _exchanges(export, name):
                if exchange is None:
                    unreadable += 1
                    continue
                undated += exchange.at is None
                chat = f"web:{exchange.chat_id}" if exchange.chat_id else ""
                chats.setdefault(chat or f"activity:{exchange.key()}", []).append(exchange)
        except ExportError as exc:
            failure = exc
    for chat_id, exchanges in chats.items():
        yield _conversation(chat_id, exchanges)
    if unreadable:
        yield ScanWarning(message=f"{unreadable} 条 Gemini 记录没有可读的文字，已跳过")
    if undated:
        yield ScanWarning(message=f"{undated} 条 Gemini 记录的时间无法识别，已按无时间导入")
    if failure:
        raise failure


def _exchanges(export: ExportFile, name: str) -> Iterator[Exchange | None]:
    if export.starts_with(name, "["):
        for record in export.records(name):
            if _is_gemini(as_dict(record)):
                yield from _from_json(record)
        return
    with export.open(name) as handle:
        yield from _from_html(handle)


def _conversation(external_id: str, exchanges: Iterable[Exchange]) -> CanonicalConversation:
    # Takeout lists the newest entry first, which decides between equal times.
    newest_last = reversed(list(exchanges))
    ordered = sorted(newest_last, key=lambda e: e.at.timestamp() if e.at else 0.0)
    log = MessageLog()
    for exchange in ordered:
        key = exchange.key()
        files = [
            CanonicalAttachment(external_id=f"file-{number}", filename=name)
            for number, name in enumerate(exchange.files)
        ]
        log.add(f"{key}:user", "user", exchange.prompt, created_at=exchange.at, attachments=files)
        log.add(f"{key}:assistant", "assistant", exchange.reply, created_at=exchange.at)
    times = [exchange.at for exchange in ordered if exchange.at]
    return CanonicalConversation(
        external_id=external_id,
        origin="web_export",
        category="chat",
        title=make_title(ordered[0].prompt),
        created_at=min(times, default=None),
        updated_at=max(times, default=None),
        messages=log.values(),
    )


# --- JSON -----------------------------------------------------------------------------


def _is_gemini(record: dict[str, Any]) -> bool:
    products = [clean_text(item) for item in as_list(record.get("products"))]
    return any(map(_PRODUCT.search, [clean_text(record.get("header")), *products]))


def _from_json(record: dict[str, Any]) -> Iterator[Exchange | None]:
    title = clean_text(record.get("title"))
    details: dict[str, str] = {}
    for item in map(as_dict, as_list(record.get("details"))):
        details[clean_text(item.get("name")).lower()] = clean_text(item.get("value"))
    prompt = details.get("request") or _PROMPTED.sub("", title)
    reply = "\n\n".join(
        html_to_markdown(clean_text(as_dict(item).get("html")))
        for item in as_list(record.get("safeHtmlItem"))
    ).strip() or details.get("response", "")
    subtitles = [clean_text(as_dict(s).get("name")) for s in as_list(record.get("subtitles"))]
    raw_prompt = "\n".join(part for part in [prompt, *subtitles] if part.strip()).strip()
    texts, noted_files = _split_notes(subtitles)
    if not reply and _CREATED.match(title):
        reply, texts = "\n".join(texts).strip(), []
    if not reply and prompt == title and _OTHER_ACTIVITY.match(title):
        # "Used Gemini Apps" and the like; worth a warning only if there was more to it.
        if record.get("userInteractions"):
            yield None
        return
    prompt = "\n".join(part for part in [prompt, *texts] if part.strip())
    if not raw_prompt and not reply:
        yield None
        return
    names = [
        optional_text(as_dict(item).get("name") if isinstance(item, dict) else item)
        for item in [*as_list(record.get("attachedFiles")), record.get("imageFile")]
    ]
    yield Exchange(
        prompt=prompt.strip(),
        reply=reply,
        at=parse_time(record.get("time")),
        time_text=clean_text(record.get("time")),
        chat_id=_linked_chat(record),
        files=_file_names([name for name in names if name], noted_files),
        raw_prompt=raw_prompt,
    )


def _linked_chat(record: dict[str, Any]) -> str | None:
    """The chat of an entry. One that names several, after branching, belongs to the first."""
    links = [record.get("titleUrl")]
    for item in map(as_dict, as_list(record.get("details"))):
        links += [item.get("url"), item.get("name")]
    return next((match[1] for link in links if (match := _CHAT_URL.match(clean_text(link)))), None)


def _split_notes(parts: Iterable[str]) -> tuple[list[str], list[str]]:
    """Separate text from the notes about attachments, and return the file names in these."""
    texts, files = [], []
    for part in parts:
        if match := _FILE_NOTE.fullmatch(part.strip()):
            files.append(match[1].strip())
        elif part.strip() and not _NOTE.fullmatch(part.strip()):
            texts.append(part)
    return texts, files


def _file_names(listed: Iterable[str], noted: Iterable[str]) -> list[str]:
    """Every file once. Takeout stores `photo.png` as `photo-1a2b3c.png`, for example.

    The notes show the original names. They only count if no stored file belongs to them.
    """

    def stem(name: str) -> str:
        return re.sub(r"[\W_]+", "", name.rpartition(".")[0] or name).lower()[:20]

    names = list(dict.fromkeys(re.split(r"[\\/]", name)[-1] for name in listed))
    stems = [stem(name) for name in names]
    for name in noted:
        if not any(stored.startswith(stem(name)) for stored in stems):
            names.append(name)
    return [name for name in dict.fromkeys(names) if name and not is_sensitive_path(name)]


# --- HTML -----------------------------------------------------------------------------


def _from_html(handle: BinaryIO) -> Iterator[Exchange | None]:
    decode = codecs.getincrementaldecoder("utf-8-sig")(errors="replace").decode
    parser = _ActivityPage()
    while data := handle.read(_CHUNK):
        parser.feed(decode(data))
        yield from parser.take()
    parser.close()
    parser.finish()
    yield from parser.take()


class _ActivityPage(HTMLParser):
    """Collects one exchange from every `outer-cell`.

    The first `content-cell` of an entry holds the prompt, the date and the answer, in this
    order. The heading and the caption name the product, and the caption links to the chat.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._done: list[Exchange | None] = []
        self._depth = 0
        self._entry_depth: int | None = None
        self._cell_depth: int | None = None
        self._reset_entry()

    def _reset_entry(self) -> None:
        self._label = ""
        self._cells = 0
        self._prompt = ""
        self._time_text: str | None = None
        self._reply = MarkdownWriter()
        self._chat_id: str | None = None

    def take(self) -> list[Exchange | None]:
        done, self._done = self._done, []
        return done

    def _in_main_cell(self) -> bool:
        return self._cell_depth is not None and self._cells == 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "div":
            self._depth += 1
            classes = (values.get("class") or "").split()
            if "outer-cell" in classes:
                self.finish()
                self._entry_depth = self._depth
                return
            if self._entry_depth is None:
                return
            if "content-cell" in classes and self._cell_depth is None:
                self._cell_depth = self._depth
                self._cells += 1
                return
        # Links in the answer may lead to any chat, so they say nothing about this one.
        in_caption = self._cell_depth is not None and self._cells > 1
        in_prompt = self._in_main_cell() and self._time_text is None
        if tag == "a" and self._chat_id is None and (in_caption or in_prompt):
            match = _CHAT_URL.match((values.get("href") or "").strip())
            self._chat_id = match[1] if match else None
        if not self._in_main_cell():
            return
        if self._time_text is not None:
            self._reply.start(tag, values)
        elif tag == "br":
            if not self._take_time():
                self._prompt += "\n"
        elif tag not in ("a", "span", "b", "i", "em", "strong", "img"):
            # The answer begins; a date in an unknown language stays as text.
            if not self._take_time(anything=True):
                self._time_text = ""
            self._reply.start(tag, values)

    def _take_time(self, anything: bool = False) -> bool:
        """Move the last line out of the prompt if it is the date of the entry."""
        lines = self._prompt.rstrip().split("\n")
        if len(lines) < 2 or not (
            _DATE_EN.fullmatch(lines[-1].strip())
            or _DATE_ZH.fullmatch(lines[-1].strip())
            or (anything and _looks_like_time(lines[-1]))
        ):
            return False
        self._time_text = lines[-1].strip()
        self._prompt = "\n".join(lines[:-1])
        return True

    def handle_endtag(self, tag: str) -> None:
        if tag == "div":
            depth = self._depth
            self._depth = max(0, depth - 1)
            if depth == self._entry_depth:
                self.finish()
                return
            if depth == self._cell_depth:
                if self._cells == 1 and self._time_text is None:
                    self._take_time(anything=True)
                self._cell_depth = None
                return
        if self._in_main_cell() and self._time_text is not None:
            self._reply.end(tag)

    def handle_data(self, data: str) -> None:
        if self._entry_depth is None:
            return
        if not self._in_main_cell():
            self._label += data + " "
        elif self._time_text is not None:
            self._reply.text(data)
        else:
            self._prompt += data

    def finish(self) -> None:
        """Close the current entry, also when the file ends in the middle of it."""
        if self._entry_depth is not None and _PRODUCT.search(self._label):
            title = clean_text(self._prompt.replace("\xa0", " ")).strip()
            prompt = _PROMPTED.sub("", title)
            reply = clean_text(self._reply.result())
            raw_prompt = prompt
            prompt, files = _without_trailing_notes(prompt)
            if not reply and _CREATED.match(title):
                prompt, _, reply = (part.strip() for part in prompt.partition("\n"))
            if reply or not _OTHER_ACTIVITY.match(title):
                time_text = self._time_text or ""
                exchange = Exchange(
                    prompt,
                    reply,
                    parse_date(time_text),
                    time_text,
                    self._chat_id,
                    _file_names([], files),
                    raw_prompt,
                )
                self._done.append(exchange if raw_prompt or reply else None)
        self._entry_depth = self._cell_depth = None
        self._reset_entry()


def _without_trailing_notes(prompt: str) -> tuple[str, list[str]]:
    """In HTML the notes are just the last lines of the prompt.

    A list at the end of a prompt looks like file names, so these need a note before them.
    """
    lines = prompt.split("\n")
    first = len(lines)
    for index in range(len(lines) - 1, 0, -1):
        line = lines[index].strip()
        if _NOTE.fullmatch(line):
            first = index
        elif line and not _FILE_NOTE.fullmatch(line):
            break
    return "\n".join(lines[:first]).strip(), _split_notes(lines[first:])[1]


# --- Dates in HTML --------------------------------------------------------------------

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_CLOCK = r"(?P<hour>\d{1,2}):(?P<minute>\d\d):(?P<second>\d\d)"
_DATE_EN = re.compile(
    rf"(?P<month>[A-Z][a-z]{{2}})[a-z]* (?P<day>\d{{1,2}}), (?P<year>\d{{4}}),?\s+{_CLOCK}"
    r"\s*(?P<half>[AP]M)?(?:\s+(?P<zone>\S+))?"
)
_DATE_ZH = re.compile(
    r"(?P<year>\d{4})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日\s*(?P<before>[A-Z]\S*)?\s*"
    rf"(?P<half>上午|下午)?\s*{_CLOCK}(?:\s*(?P<zone>[A-Z]\S*))?"
)
_OFFSET = re.compile(r"(?:GMT|UTC)(?:([+\-\u2212])(\d{1,2})(?::?(\d\d))?)?")
# Abbreviations with a single meaning. CST, for example, is both Chinese and American time.
_ZONES = {
    "Z": 0,
    "EST": -5,
    "EDT": -4,
    "CDT": -5,
    "MST": -7,
    "MDT": -6,
    "PST": -8,
    "PDT": -7,
    "CET": 1,
    "CEST": 2,
    "HKT": 8,
    "SGT": 8,
    "JST": 9,
    "KST": 9,
}


def _looks_like_time(line: str) -> bool:
    return len(line) <= 60 and bool(re.search(r"\d[:.]\d\d", line) and re.search(r"\d{4}", line))


def parse_date(text: str) -> datetime | None:
    """Read a Takeout date in English or Chinese. None if it is anything else, or if the
    time zone is not certain: no time is better than a wrong one."""
    text = text.replace("\u202f", " ").replace("\xa0", " ").strip()
    match = _DATE_EN.fullmatch(text) or _DATE_ZH.fullmatch(text)
    if match is None:
        return None
    parts = match.groupdict()
    zone = parts.get("zone") or parts.get("before") or "UTC"
    if offset := _OFFSET.fullmatch(zone):
        minutes = int(offset[2] or 0) * 60 + int(offset[3] or 0)
        minutes = -minutes if offset[1] in ("-", "\u2212") else minutes
    elif zone in _ZONES:
        minutes = _ZONES[zone] * 60
    else:
        return None
    month = parts["month"]
    hour = int(parts["hour"])
    if parts["half"]:
        hour = hour % 12 + (12 if parts["half"] in ("PM", "下午") else 0)
    try:
        return datetime(
            int(parts["year"]),
            int(month) if month.isdigit() else _MONTHS.index(month.lower()) + 1,
            int(parts["day"]),
            hour,
            int(parts["minute"]),
            int(parts["second"]),
            tzinfo=timezone(timedelta(minutes=minutes)),
        ).astimezone(UTC)
    except (ValueError, OverflowError):
        return None
