"""Turns the HTML of a Gemini answer into Markdown, using only the standard library."""

from __future__ import annotations

import re
from html.parser import HTMLParser

_BLOCKS = frozenset({"p", "div", "section", "article", "blockquote", "table", "dl", "figure"})
_INLINE = {"strong": "**", "b": "**", "em": "*", "i": "*", "code": "`"}
_SKIPPED = frozenset({"script", "style", "template"})
_BULLET = re.compile(r"(?:^|\n)\s*(?:-|\d+\.|>) $")


class MarkdownWriter:
    """Receives parser events and collects Markdown."""

    def __init__(self) -> None:
        self._parts: list[str] = []
        self._tail = "\n\n"
        self._lists: list[int | None] = []  # the next number, or None for bullets
        self._links: list[str | None] = []
        self._skipping = 0
        self._pre = False
        self._cells: list[int] = []  # cells in the current row of each open table
        self._first_row = False

    def _write(self, text: str) -> None:
        if text:
            self._parts.append(text)
            self._tail = (self._tail + text)[-16:]

    def _break(self, lines: int) -> None:
        """Make sure at least ``lines`` line breaks precede what comes next."""
        if self._cells:
            self._write("" if self._tail.endswith(" ") else " ")
        elif not _BULLET.search(self._tail):
            if self._tail.endswith(" "):
                self._parts[-1] = self._parts[-1].rstrip(" ")
                self._tail = self._tail.rstrip(" ")
            present = len(self._tail) - len(self._tail.rstrip("\n"))
            self._write("\n" * (lines - present))

    def start(self, tag: str, attrs: dict[str, str | None]) -> None:
        if tag in _SKIPPED:
            self._skipping += 1
        elif self._pre:
            self._write("\n" if tag == "br" else "")
        elif tag == "br":
            self._write(" " if self._cells else "\n")
        elif tag == "pre":
            self._break(2)
            self._write("```\n")
            self._pre = True
        elif tag in ("ul", "ol"):
            self._break(1 if self._lists else 2)
            self._lists.append(1 if tag == "ol" else None)
        elif tag == "li":
            self._break(1)
            number = self._lists[-1] if self._lists else None
            self._write(
                "   " * (len(self._lists) - 1) + ("- " if number is None else f"{number}. ")
            )
            if number is not None:
                self._lists[-1] = number + 1
        elif re.fullmatch(r"h[1-6]", tag):
            self._break(2)
            self._write("#" * int(tag[1]) + " ")
        elif tag == "hr":
            self._break(2)
            self._write("---\n\n")
        elif tag == "tr":
            self._write("" if self._tail.endswith("\n") else "\n")
            self._write("|")
            self._cells.append(0)
        elif tag in ("td", "th"):
            self._write(" ")
        elif tag == "a":
            href = attrs.get("href") or ""
            self._links.append(href if re.match(r"https?://[^\s()]+$", href) else None)
            self._write("[" if self._links[-1] else "")
        elif tag == "img":
            self._write("[image]")
        elif tag in _INLINE:
            self._write(_INLINE[tag])
        elif tag in _BLOCKS:
            self._break(1 if self._lists else 2)
            if tag == "table":
                self._first_row = True
            elif tag == "blockquote":
                self._write("> ")

    def end(self, tag: str) -> None:
        if tag in _SKIPPED:
            self._skipping = max(0, self._skipping - 1)
        elif tag == "pre":
            if self._pre:
                self._write("" if self._tail.endswith("\n") else "\n")
                self._write("```")
            self._pre = False
        elif self._pre:
            return
        elif tag in ("ul", "ol"):
            if self._lists:
                self._lists.pop()
        elif tag in ("td", "th"):
            if self._cells:
                self._cells[-1] += 1
                self._write(" |")
        elif tag == "tr":
            if self._cells:
                count = self._cells.pop()
                if self._first_row:
                    self._write("\n|" + " --- |" * count)
                self._first_row = False
        elif tag == "a":
            if self._links and (href := self._links.pop()):
                self._write(f"]({href})")
        elif tag in _INLINE:
            self._write(_INLINE[tag])
        elif tag in _BLOCKS or re.fullmatch(r"h[1-6]", tag):
            self._break(1 if self._lists else 2)

    def text(self, data: str) -> None:
        if self._skipping:
            return
        if not self._pre:
            data = re.sub(r"\s+", " ", data)
            if self._tail.endswith(("\n", " ")):
                data = data.lstrip()
            if self._cells:
                data = data.replace("|", "\\|")
        self._write(data)

    def result(self) -> str:
        return "".join(self._parts).strip()


class _Converter(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.writer = MarkdownWriter()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.writer.start(tag, dict(attrs))

    def handle_endtag(self, tag: str) -> None:
        self.writer.end(tag)

    def handle_data(self, data: str) -> None:
        self.writer.text(data)


def html_to_markdown(html: str) -> str:
    converter = _Converter()
    converter.feed(html)
    converter.close()
    return converter.writer.result()
