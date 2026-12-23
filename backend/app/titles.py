"""Finds a readable title in a prompt that an application has wrapped in markup.

Coding agents send their own notes in the user's name, for example
`<system-reminder>…</system-reminder>`. None of that belongs in a list of conversations.
"""

from __future__ import annotations

import html
import re

TITLE_LENGTH = 80

# Never written by the user, wherever it appears. Without an end tag it runs to the end.
_NOISE = re.compile(
    r"<(system-reminder|system-note|task-notification|local-command-[a-z]+|command-message"
    r"|ide_[a-z_]+)(?:\s[^<>]*)?>.*?(?:</\1>|\Z)",
    re.DOTALL,
)
# Any other block at the start whose name has a hyphen or underscore, which HTML tags do not.
_WRAPPER = re.compile(
    r"\s*<([a-z][a-z0-9]*(?:[-_][a-z0-9]+)+)(?:\s[^<>]*)?>.*?(?:</\1>|\Z)", re.DOTALL
)
# Envelopes that carry messages of several senders.
_ENVELOPE = re.compile(r"\s*<(?:wake|coordinator-relay|project_claude_message)\b")
_FROM_USER = re.compile(
    r"<(message)\b(?=[^<>]*\bfrom=\"human\")([^<>]*)>(.*?)</message>"
    r"|<(cited)\b(?=[^<>]*\bauthor=\"user\")([^<>]*)>(.*?)</cited>",
    re.DOTALL,
)
_COMMAND = re.compile(r"<command-(name|args)>(.*?)</command-\1>", re.DOTALL)
_TAG = re.compile(r"</?[a-zA-Z][^<>]*>")


def shorten(text: str) -> str | None:
    return " ".join(text.split())[:TITLE_LENGTH].strip() or None


def is_envelope(text: str | None) -> bool:
    """Whether the coordinator of a Claude project sent this message."""
    return _ENVELOPE.match(text or "") is not None


def prompt_title(text: str) -> str | None:
    """The user's own words in ``text``, or None if there are none."""
    if is_envelope(text):
        found = [
            (match[2] or match[5] or "", match[3] or match[6] or "")
            for match in _FROM_USER.finditer(text)
        ]
        # The one that woke the agent up; the others are earlier messages for context.
        found.sort(key=lambda item: 'trigger="true"' not in item[0])
        text = html.unescape(found[0][1]) if found else ""
    command = {name: value.strip() for name, value in _COMMAND.findall(text)}
    if command.get("args"):
        return shorten(f"{command.get('name', '')} {command['args']}")
    text = _NOISE.sub(" ", text)
    while match := _WRAPPER.match(text):
        text = text[match.end() :]
    return shorten(text)


def fallback_title(text: str) -> str | None:
    """For conversations without any words of the user: a bare command, or what is wrapped."""
    if match := re.search(r"<command-name>(.*?)</command-name>", text, re.DOTALL):
        return shorten(match[1])
    return shorten(html.unescape(_TAG.sub(" ", _NOISE.sub(" ", text))))
