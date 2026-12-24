"""Imports of web exports: parsing, recognition, archive safety, API and CLI."""

from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import FIXTURES
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from app import cli
from app.adapters import AdapterRegistry, exports
from app.adapters.base import CanonicalConversation, ScanWarning
from app.adapters.exports import ExportError, ExportFile
from app.adapters.gemini_export import parse_date
from app.adapters.html_text import html_to_markdown
from app.config import ConfigStore, SourceConfig
from app.db import repository, transaction
from app.services import importer
from app.services.importer import detect_provider, import_web_export
from app.services.sync import sync_providers

SAMPLES = FIXTURES / "web_exports"
CHATGPT = SAMPLES / "chatgpt_conversations.json"
CLAUDE = SAMPLES / "claude_conversations.json"
GEMINI_JSON = SAMPLES / "gemini_MyActivity.json"
GEMINI_HTML = SAMPLES / "gemini_MyActivity.html"
URL = "/api/v1/import/web"


def make_zip(path: Path, entries: dict[str, bytes | str | Path]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data.read_bytes() if isinstance(data, Path) else data)
    return path


def parse(registry: AdapterRegistry, provider: str, path: Path) -> list[CanonicalConversation]:
    events = list(registry.get(provider).parse_web_export(path))
    assert not [event for event in events if isinstance(event, ScanWarning)]
    assert all(event.origin == "web_export" for event in events)
    assert all(event.source_path is None for event in events)
    return events


def outline(conversation: CanonicalConversation) -> list[tuple[str, str, str]]:
    return [(m.role, m.kind, m.content) for m in conversation.messages]


@pytest.fixture
def chatgpt_zip(tmp_path: Path) -> Path:
    entries = {"conversations.json": CHATGPT, "chat.html": "<html></html>", "user.json": "{}"}
    return make_zip(tmp_path / "chatgpt.zip", entries)


# --- ChatGPT --------------------------------------------------------------------------


def test_chatgpt_main_branch(registry: AdapterRegistry, chatgpt_zip: Path) -> None:
    first, second = parse(registry, "chatgpt", chatgpt_zip)
    assert first.external_id == "c0000000-0000-4000-8000-000000000001"
    assert (first.title, first.model) == ("看图", "gpt-demo")
    assert first.updated_at == datetime(2026, 1, 1, 9, 0, 15, tzinfo=UTC)
    assert first.metadata == {"archived": True, "other_branch_messages": 2}
    assert outline(first) == [
        ("user", "text", "[image]\n帮我看看这张图"),
        ("assistant", "thinking", "分析\n先看图里的箭头"),
        ("assistant", "tool_call", "print(1 + 1)"),
        ("tool", "tool_result", "2"),
        ("assistant", "text", "```python\nx = 1\n```"),
        ("assistant", "text", "第一段\n第二段"),
    ]
    assert [m.external_id for m in first.messages] == ["q", "think", "call", "out", "code", "a"]
    assert [m.tool_name for m in first.messages[2:4]] == ["python", "python"]
    assert [a.filename for a in first.messages[0].attachments] == ["diagram.png", ".env"]

    # Without a current node the messages are ordered by time.
    assert second.external_id.endswith("2")
    assert [m.content for m in second.messages] == ["先来的提问", "后来的回答"]


def test_chatgpt_accepts_the_bare_file(registry: AdapterRegistry, chatgpt_zip: Path) -> None:
    assert parse(registry, "chatgpt", CHATGPT) == parse(registry, "chatgpt", chatgpt_zip)


def test_chatgpt_split_exports(registry: AdapterRegistry, tmp_path: Path) -> None:
    records = json.loads(CHATGPT.read_bytes())
    entries = {f"export/conversations-{i:03}.json": json.dumps([r]) for i, r in enumerate(records)}
    path = make_zip(tmp_path / "split.zip", entries)
    assert detect_provider(path) == "chatgpt"
    assert parse(registry, "chatgpt", path) == parse(registry, "chatgpt", CHATGPT)


def test_chatgpt_survives_a_loop(registry: AdapterRegistry, tmp_path: Path) -> None:
    def node(name: str, parent: str) -> dict:
        content = {"content_type": "text", "parts": [name]}
        message = {"id": name, "author": {"role": "user"}, "content": content}
        return {"id": name, "parent": parent, "message": message}

    record = {"id": "x", "current_node": "a", "mapping": {"a": node("a", "b"), "b": node("b", "a")}}
    file = tmp_path / "loop.json"
    file.write_text(json.dumps([record]), encoding="utf-8")
    assert [m.content for m in parse(registry, "chatgpt", file)[0].messages] == ["b", "a"]


def chatgpt_record(name: str, text: str, **fields: object) -> dict:
    message = {
        "id": f"{name}-1",
        "author": {"role": "assistant"},
        "content": {"content_type": "text", "parts": [text]},
    }
    mapping = {"n": {"id": "n", "parent": None, "message": message}}
    return {"id": name, "title": name, "current_node": "n", "mapping": mapping, **fields}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A fact.\ue200cite\ue202turn0search1\ue202turn0search2\ue201\nNext", "A fact.\nNext"),
        ("From a file\ue200filecite\ue202turn1file0\ue202L1-L9\ue201.", "From a file."),
        ("A\ue200memcite\ue202x\ue201\ue200i\ue202y\ue201 B\ue200genui\ue202{}\ue201", "A B"),
        ('In \ue200entity\ue202["city","示例城","a town"]\ue201, today', "In 示例城, today"),
        ("Bad \ue200entity\ue202[broken\ue201x", "Bad x"),
        ('Bad \ue200entity\ue202["city"]\ue201x \ue200entity\ue2027\ue201y', "Bad x y"),
        ("\ue203Quoted text\ue204 and \ue206more", "Quoted text and more"),
        (
            "```py\nif x:\n    y = [1]  # ok\n```\ue200cite\ue202a\ue201",
            "```py\nif x:\n    y = [1]  # ok\n```",
        ),
        ("Other private signs \ue000 \uf8ff stay", "Other private signs \ue000 \uf8ff stay"),
    ],
)
def test_chatgpt_reference_marks(
    registry: AdapterRegistry, tmp_path: Path, text: str, expected: str
) -> None:
    file = tmp_path / "conversations.json"
    file.write_text(json.dumps([chatgpt_record("a", text)]), encoding="utf-8")
    [conversation] = parse(registry, "chatgpt", file)
    assert [m.content for m in conversation.messages] == [expected]


def test_chatgpt_projects(registry: AdapterRegistry, tmp_path: Path) -> None:
    records = [
        chatgpt_record("new", "x", conversation_template_id="g-p-new", gizmo_id=None),
        chatgpt_record("old", "x", conversation_template_id="other", gizmo_id="g-p-old"),
        chatgpt_record("none", "x", conversation_template_id=None),
    ]
    file = tmp_path / "conversations.json"
    file.write_text(json.dumps(records), encoding="utf-8")
    found = [(c.category, c.metadata.get("gizmo_id")) for c in parse(registry, "chatgpt", file)]
    assert found == [("project", "g-p-new"), ("project", "g-p-old"), ("chat", None)]


def test_chatgpt_group_chats(registry: AdapterRegistry, tmp_path: Path) -> None:
    def message(name: str, minute: int, **fields: object) -> dict:
        time = f"2026-01-01T00:0{minute}:00Z"
        return {"id": name, "role": "user", "text": name, "created_at": time, **fields}

    widget = {"target_id": "w", "type": "widget", "title": None, "url": None}
    messages = [  # the newest comes first
        message("d", 3, role="somebody", text="d\ue200cite\ue202x\ue201"),
        message("c", 2, role="assistant"),
        message("b", 2, text="", attachments=[widget]),
        message("a", 1, attachments=[]),
    ]
    times = {"created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:03:00Z"}
    chats = [
        {"id": "same", "name": "Trip", "messages": messages, **times},
        {"id": "empty", "name": "Nothing", "messages": [], **times},
        {"name": "No id", "messages": messages, **times},
    ]

    def export(content: object) -> Path:
        entries = {
            "conversations-000.json": json.dumps([chatgpt_record("same", "x")]),
            "group_chats.json": json.dumps(content),
        }
        return make_zip(tmp_path / "groups.zip", entries)

    path = export({"version": 1, "chats": chats})
    assert detect_provider(path) == "chatgpt"
    usual, group, warning = registry.get("chatgpt").parse_web_export(path)
    assert usual.external_id == "same"
    assert (group.external_id, group.title, group.category) == ("group:same", "Trip", "chat")
    assert (group.origin, group.metadata) == ("web_export", {"group_chat": True})
    assert group.updated_at == datetime(2026, 1, 1, 0, 3, tzinfo=UTC)
    assert [(m.external_id, m.role, m.content) for m in group.messages] == [
        ("a", "user", "a"),
        ("b", "user", "[file]"),
        ("c", "assistant", "c"),
        ("d", "user", "d"),
    ]
    assert [a.filename for a in group.messages[1].attachments] == ["widget"]
    assert isinstance(warning, ScanWarning)
    assert len(parse(registry, "chatgpt", export({"chats": []}))) == 1


# --- Claude ---------------------------------------------------------------------------


def test_claude_blocks_and_plain_text(registry: AdapterRegistry, tmp_path: Path) -> None:
    path = make_zip(tmp_path / "claude.zip", {"conversations.json": CLAUDE, "users.json": "[]"})
    assert detect_provider(path) == "claude"
    first, second = parse(registry, "claude", path)
    assert first.external_id == "d0000000-0000-4000-8000-000000000001"
    assert first.title == "新版块结构"
    assert outline(first) == [
        ("user", "text", "读一下附件"),
        ("assistant", "thinking", "需要先搜索"),
        ("assistant", "tool_call", '{"query": "示例"}'),
        ("tool", "tool_result", "搜索结果"),
        ("assistant", "text", "这是结论"),
        ("user", "text", "[file]"),
    ]
    assert [m.tool_name for m in first.messages[2:4]] == ["web_search", "web_search"]
    assert [a.filename for a in first.messages[0].attachments] == [
        "notes.txt",
        "id_rsa",
        "chart.png",
    ]
    assert [a.filename for a in first.messages[-1].attachments] == ["only-a-file.pdf"]
    assert "附件全文不入库" not in first.model_dump_json()
    assert second.title is None
    assert outline(second) == [("user", "text", "旧版提问"), ("assistant", "text", "旧版回答")]
    assert parse(registry, "claude", CLAUDE) == [first, second]


def test_claude_newer_blocks(registry: AdapterRegistry, tmp_path: Path) -> None:
    hit = {"type": "knowledge", "title": "标题", "url": "https://example.com", "text": "摘录"}
    made = {"type": "local_resource", "name": "report.md", "file_path": "/demo/report.md"}
    secret = {"type": "local_resource", "name": ".env"}
    blocks = [
        {"type": "thinking", "thinking": "", "summaries": [{"summary": "一"}, {"summary": "二"}]},
        {"type": "thinking", "thinking": "", "summaries": []},
        {"type": "tool_result", "content": [hit, made, secret]},
        {"type": "text", "text": "完成"},
    ]
    question = [
        {"type": "injected_prompt_block", "prompt": "系统注入"},
        {"type": "image", "file_uuid": "f1", "source": None},
        {"type": "text", "text": "提问"},
    ]
    messages = [
        {"uuid": "q", "sender": "human", "content": question},
        {"uuid": "a", "sender": "assistant", "content": blocks},
    ]
    file = tmp_path / "conversations.json"
    file.write_text(json.dumps([{"uuid": "x", "chat_messages": messages}]), encoding="utf-8")
    assert outline(parse(registry, "claude", file)[0]) == [
        ("user", "text", "[image]"),
        ("user", "text", "提问"),
        ("assistant", "thinking", "一\n\n二"),
        ("tool", "tool_result", "标题\nhttps://example.com\n摘录\n[file] report.md\n[file]"),
        ("assistant", "text", "完成"),
    ]


# --- Gemini ---------------------------------------------------------------------------

REPLY = "可以用 **FTS5**：\n\n- 建索引\n- 查 `MATCH`\n\n```\nSELECT 1\n  FROM t;\n```"


def test_gemini_json(registry: AdapterRegistry, tmp_path: Path) -> None:
    # Takeout translates names; the content decides.
    entries = {
        "Takeout/我的活动/Gemini 应用/我的活动.json": GEMINI_JSON,
        "Takeout/archive_browser.html": "<html></html>",
    }
    path = make_zip(tmp_path / "takeout.zip", entries)
    assert detect_provider(path) == "gemini"
    single, chat = parse(registry, "gemini", path)
    assert outline(single) == [
        ("user", "text", "怎么做全文检索？"),
        ("assistant", "text", REPLY),
    ]
    assert single.created_at == datetime(2026, 1, 3, 10, 0, 5, 123000, tzinfo=UTC)
    assert [a.filename for a in single.messages[0].attachments] == ["schema.sql"]
    assert single.external_id.startswith("activity:")

    assert chat.external_id == "web:0123456789abcdef"
    assert chat.title == "同一对话的开头"
    assert [m.content for m in chat.messages] == [
        "同一对话的开头",
        "开头的回答",
        "同一对话的追问",
        "追问的回答",
    ]


def test_gemini_html(registry: AdapterRegistry, tmp_path: Path) -> None:
    path = make_zip(
        tmp_path / "takeout.zip", {"Takeout/My Activity/Gemini Apps/MyActivity.html": GEMINI_HTML}
    )
    assert detect_provider(path) == "gemini"
    first, second = parse(registry, "gemini", path)
    assert outline(first) == [
        ("user", "text", "怎么做全文检索？"),
        ("assistant", "text", REPLY),
    ]
    assert outline(second) == [
        ("user", "text", "第一行\n第二行 <b>"),
        ("assistant", "text", "多层\n\n嵌套\n\n回答"),
    ]
    assert second.created_at == datetime(2026, 1, 4, 10, 0, tzinfo=UTC)
    # The same exchange has the same id in both formats.
    assert first.external_id == parse(registry, "gemini", GEMINI_JSON)[0].external_id


def test_gemini_request_and_response_details(registry: AdapterRegistry, tmp_path: Path) -> None:
    details = [{"name": "Request", "value": "提问"}, {"name": "Response", "value": "回答"}]
    base = {"header": "Gemini", "title": "Used Gemini Apps", "products": ["Gemini Apps"]}
    file = tmp_path / "MyActivity.json"
    file.write_text(
        json.dumps(
            [
                {**base, "time": "2026-01-01T00:00:00Z", "details": details},
                {**base, "time": "2026-01-01T00:01:00Z", "userInteractions": [{}]},
            ]
        ),
        encoding="utf-8",
    )
    conversation, warning = registry.get("gemini").parse_web_export(file)
    assert outline(conversation) == [("user", "text", "提问"), ("assistant", "text", "回答")]
    assert isinstance(warning, ScanWarning)


def gemini(tmp_path: Path, registry: AdapterRegistry, *records: dict) -> list:
    base = {"header": "Gemini Apps", "products": ["Gemini Apps"], "time": "2026-01-01T00:00:00Z"}
    file = tmp_path / "MyActivity.json"
    file.write_text(json.dumps([{**base, **record} for record in records]), encoding="utf-8")
    return list(registry.get("gemini").parse_web_export(file))


def answered(title: str, **fields: object) -> dict:
    return {"title": title, "safeHtmlItem": [{"html": "<p>Answer</p>"}], **fields}


def notes(*names: str) -> list[dict]:
    return [{"name": name} for name in names]


def test_gemini_log_entries_are_left_out(registry: AdapterRegistry, tmp_path: Path) -> None:
    titles = [
        "Used Gemini Apps",
        "Cleared previous feedback",
        "Gave feedback: Good response",
        "Selected preferred draft",
        "Created Gemini Canvas titled Demo",
        "Branched a chat",
    ]
    logs = [{"title": title} for title in titles]
    logs.append({"title": "Gave feedback: Bad response", "subtitles": notes("Synthetic reason")})
    assert gemini(tmp_path, registry, *logs) == []
    kept = gemini(
        tmp_path,
        registry,
        answered("Branched a chat"),
        {"title": "Prompted Created by whom?"},  # a prompt, although nobody answered
    )
    assert [c.messages[0].content for c in kept] == ["Branched a chat", "Created by whom?"]


def test_gemini_canvas_keeps_its_text(registry: AdapterRegistry, tmp_path: Path) -> None:
    title = "Created Gemini Canvas titled Demo"
    text = "# Demo\n\n- first\n- second"
    [canvas] = gemini(tmp_path, registry, {"title": title, "subtitles": notes(text)})
    assert outline(canvas) == [("user", "text", title), ("assistant", "text", text)]


def test_gemini_attachments(registry: AdapterRegistry, tmp_path: Path) -> None:
    record = answered(
        "Prompted Compare:\n- one\n- two",
        subtitles=notes(
            "Attached 4 files.",
            "-  photo.png",
            "-  My notes.txt",
            "-  id_rsa",
            "1 generated image.",
            "Audio included.",
            "A remark",
        ),
        attachedFiles=["Takeout/photo-1a2b3c.png", "generated-4d5e6f.jpg", "id_rsa"],
        imageFile="photo-1a2b3c.png",
    )
    only_image = answered("Prompted Look", imageFile="other.jpg", time="2026-01-02T00:00:00Z")
    first, second = gemini(tmp_path, registry, record, only_image)
    prompt = first.messages[0]
    assert prompt.content == "Compare:\n- one\n- two\nA remark"
    # Every file once; the notes only add what is not listed.
    names = [a.filename for a in prompt.attachments]
    assert names == ["photo-1a2b3c.png", "generated-4d5e6f.jpg", "My notes.txt"]
    assert [a.filename for a in second.messages[0].attachments] == ["other.jpg"]


CHAT_A = "https://gemini.google.com/app/00000000000000aa"
CHAT_B = "https://gemini.google.com/app/00000000000000bb"


def links(*urls: str) -> list[dict]:
    return [{"name": url, "url": url} for url in urls]


def test_gemini_chats_are_put_together_by_their_link(
    registry: AdapterRegistry, tmp_path: Path
) -> None:
    same = "2026-01-01T00:02:00Z"
    # The newest entry comes first, also within a second.
    chat, alone = gemini(
        tmp_path,
        registry,
        answered("Prompted Fourth", details=[{"name": CHAT_A}], time="2026-01-01T00:03:00Z"),
        answered("Prompted Third", details=links(CHAT_A), time=same),
        answered("Prompted Second", details=links(f"{CHAT_A}?target=agent"), time=same),
        answered("Prompted Alone", details=links("https://example.com/app/00000000000000aa")),
        answered("Prompted First", details=links(CHAT_A), time="2026-01-01T00:01:00Z"),
    )
    assert (chat.external_id, chat.title) == ("web:00000000000000aa", "First")
    assert [m.content for m in chat.messages if m.role == "user"] == [
        "First",
        "Second",
        "Third",
        "Fourth",
    ]
    assert [m.role for m in chat.messages] == ["user", "assistant"] * 4
    assert alone.external_id.startswith("activity:")


def test_gemini_entries_with_several_chats_belong_to_the_first(
    registry: AdapterRegistry, tmp_path: Path
) -> None:
    branch, original = gemini(
        tmp_path,
        registry,
        answered("Prompted Both", details=links(CHAT_B, CHAT_A), time="2026-01-01T00:02:00Z"),
        answered("Prompted Start", details=links(CHAT_A)),
    )
    assert (branch.external_id, len(branch.messages)) == ("web:00000000000000bb", 2)
    assert (original.external_id, len(original.messages)) == ("web:00000000000000aa", 2)
    # The link of the title is the more precise one.
    [found] = gemini(
        tmp_path, registry, answered("Prompted Q", titleUrl=CHAT_A, details=links(CHAT_B))
    )
    assert found.external_id == "web:00000000000000aa"


def test_gemini_html_chats_are_linked_in_the_caption(
    registry: AdapterRegistry, tmp_path: Path
) -> None:
    def entry(prompt: str, time: str, caption: str) -> str:
        return (
            '<div class="outer-cell"><div class="header-cell">Gemini Apps</div>'
            f'<div class="content-cell">Prompted\xa0{prompt}<br>Jan 3, 2026, {time} PM GMT+8<br>'
            f'<p>See <a href="{CHAT_B}">this chat</a></p></div>'
            f'<div class="content-cell"></div><div class="content-cell">{caption}</div></div>'
        )

    link = f'<b>Details:</b><br><a href="{CHAT_A}?target=agent">link</a>'
    other = f'<a href="{CHAT_B}">other</a>'
    file = tmp_path / "MyActivity.html"
    file.write_text(
        "<html>"
        + entry("Second", "6:01:00", link + other)
        + entry("First", "6:00:00", link)
        + entry("Alone", "5:00:00", "<b>Products:</b><br>Gemini Apps")
        + "</html>",
        encoding="utf-8",
    )
    chat, alone = registry.get("gemini").parse_web_export(file)
    assert (chat.external_id, chat.title) == ("web:00000000000000aa", "First")
    assert [m.content for m in chat.messages if m.role == "user"] == ["First", "Second"]
    assert CHAT_B in chat.messages[1].content
    assert alone.external_id.startswith("activity:")


def test_gemini_ids_do_not_depend_on_the_notes(registry: AdapterRegistry, tmp_path: Path) -> None:
    # What earlier versions imported is updated, not imported a second time.
    [found] = gemini(
        tmp_path, registry, answered("Prompted Q", subtitles=notes("Attached 1 file."))
    )
    text = "2026-01-01T00:00:00+00:00\nQAttached1file."
    digest = hashlib.sha256(text.encode()).hexdigest()[:24]
    assert (found.external_id, found.title) == (f"activity:{digest}", "Q")


@pytest.mark.parametrize(
    ("lines", "prompt", "files"),
    [
        (["Q", "Attached 2 files.", "-  a.png", "-  b.txt"], "Q", ["a.png", "b.txt"]),
        (["Buy:", "- milk", "- bread"], "Buy:\n- milk\n- bread", []),
        (["Buy:", "- milk", "Attached 1 file.", "- a.png"], "Buy:\n- milk", ["a.png"]),
        (["Attached 1 file.", "What is it?"], "Attached 1 file.\nWhat is it?", []),
    ],
)
def test_gemini_html_notes(
    registry: AdapterRegistry, tmp_path: Path, lines: list[str], prompt: str, files: list[str]
) -> None:
    file = tmp_path / "MyActivity.html"
    file.write_text(
        '<html><div class="outer-cell"><div class="header-cell">Gemini Apps</div>'
        f'<div class="content-cell">Prompted\xa0{"<br>".join(lines)}<br>'
        "Jan 3, 2026, 6:00:05 PM GMT+8<br><p>Answer</p></div></div></html>",
        encoding="utf-8",
    )
    [found] = registry.get("gemini").parse_web_export(file)
    assert found.messages[0].content == prompt
    assert [a.filename for a in found.messages[0].attachments] == files


def test_gemini_unknown_date_is_reported(registry: AdapterRegistry, tmp_path: Path) -> None:
    html = GEMINI_HTML.read_text(encoding="utf-8").replace("2026年1月4日 GMT+8", "4 janv. 2026, à")
    file = tmp_path / "MonActivité.html"
    file.write_text(html, encoding="utf-8")
    events = list(registry.get("gemini").parse_web_export(file))
    assert events[1].created_at is None
    assert events[1].messages[0].content == "第一行\n第二行 <b>"
    assert events[1].messages[1].content == "多层\n\n嵌套\n\n回答"
    assert events[2].message.startswith("1 条")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Jan 3, 2026, 12:00:05 AM UTC", (2026, 1, 3, 0, 0, 5)),
        ("Jan 3, 2026, 6:00:05\u202fPM GMT+8", (2026, 1, 3, 10, 0, 5)),
        ("Jul 3, 2026, 1:00:00 AM PDT", (2026, 7, 3, 8, 0, 0)),
        ("2026年1月3日 GMT+05:30 18:00:00", (2026, 1, 3, 12, 30, 0)),
        ("2026年1月3日 下午6:00:05 GMT+8", (2026, 1, 3, 10, 0, 5)),
        ("Jan 3, 2026, 6:00:05 PM CST", None),  # China or America
        ("Foo 3, 2026, 6:00:05 PM UTC", None),
        ("Jan 40, 2026, 6:00:05 PM UTC", None),
        ("3 janv. 2026", None),
    ],
)
def test_takeout_dates(text: str, expected: tuple[int, ...] | None) -> None:
    assert parse_date(text) == (datetime(*expected, tzinfo=UTC) if expected else None)


def test_html_to_markdown() -> None:
    assert html_to_markdown(
        "<h2>标题</h2><ol><li><p>一</p><ul><li>内</li></ul></li><li>二</li></ol>"
    ) == ("## 标题\n\n1. 一\n   - 内\n2. 二")
    table = "<table><tr><th>a</th><th>b</th></tr><tr><td><p>1|2</p></td><td>3</td></tr></table>"
    assert re.sub(" +", " ", html_to_markdown(table)) == ("| a | b |\n| --- | --- |\n| 1\\|2 | 3 |")
    assert html_to_markdown("<script>alert(1)</script>好<br>的 &lt;b&gt;") == "好\n的 <b>"
    assert html_to_markdown('<a href="https://example.com/x">链接</a>') == (
        "[链接](https://example.com/x)"
    )
    assert html_to_markdown('<a href="javascript:x()">链接</a></b></td></pre></li>') == "链接**"


# --- Recognition ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sample", "provider"),
    [(CHATGPT, "chatgpt"), (CLAUDE, "claude"), (GEMINI_JSON, "gemini"), (GEMINI_HTML, "gemini")],
)
def test_files_are_recognised_by_content(tmp_path: Path, sample: Path, provider: str) -> None:
    file = tmp_path / "renamed"
    file.write_bytes(b"\xef\xbb\xbf" + sample.read_bytes())
    assert detect_provider(file) == provider


@pytest.mark.parametrize(
    "content", ["", "[]", "{}", "[1, 2]", "<html></html>", "text", '[{"a":1}]']
)
def test_unknown_files_are_rejected(
    conn: sqlite3.Connection, registry: AdapterRegistry, tmp_path: Path, content: str
) -> None:
    file = tmp_path / "file.json"
    file.write_text(content, encoding="utf-8")
    assert detect_provider(file) is None
    for provider in ("auto", "chatgpt", "claude", "gemini", "mock"):
        with pytest.raises(ExportError):
            import_web_export(conn, registry, file, provider)
    assert conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 0


def test_claude_manifest_is_explained(client: TestClient, tmp_path: Path) -> None:
    link = "https://example.com/synthetic-download"
    manifest = {
        "data_files": [
            {"category": "users", "export_url": link},
            {"category": "conversations", "export_url": link},
        ]
    }
    file = tmp_path / "manifest-demo.json"
    file.write_text(json.dumps(manifest), encoding="utf-8")
    for provider in ("auto", "claude"):
        response = upload(client, file, data={"provider": provider})
        assert response.status_code == 422
        assert "导出清单" in response.json()["detail"]
        assert "conversations-*.zip" in response.json()["detail"]
        assert "claude_code_cloud-*.zip" in response.json()["detail"]
        assert link not in response.text


def test_other_activity_is_not_gemini(
    conn: sqlite3.Connection, registry: AdapterRegistry, tmp_path: Path
) -> None:
    record = json.loads(GEMINI_JSON.read_bytes())[-1]
    path = make_zip(tmp_path / "t.zip", {"Takeout/YouTube/MyActivity.json": json.dumps([record])})
    with pytest.raises(ExportError, match="没有找到对话"):
        import_web_export(conn, registry, path)


# --- Archive safety -------------------------------------------------------------------


def test_nothing_is_written_to_disk(
    conn: sqlite3.Connection, registry: AdapterRegistry, tmp_path: Path
) -> None:
    folder = tmp_path / "zip"
    folder.mkdir()
    entries = {
        "../conversations.json": CLAUDE,
        "/conversations.json": CLAUDE,
        "C:\\conversations.json": CLAUDE,
        "conversations.json": CHATGPT,
        "../../evil.txt": "x",
        ".ssh/conversations.json": CLAUDE,
    }
    path = make_zip(folder / "slip.zip", entries)
    with ExportFile(path) as export:
        assert export.names() == ["conversations.json"]
    assert import_web_export(conn, registry, path)["provider"] == "chatgpt"
    assert list(folder.iterdir()) == [path]
    assert not (tmp_path / "evil.txt").exists()


def test_zip_bomb_is_refused_before_reading(registry: AdapterRegistry, tmp_path: Path) -> None:
    path = make_zip(tmp_path / "bomb.zip", {"conversations.json": b"[" + b" " * (32 << 20)})
    assert path.stat().st_size < 100_000
    with pytest.raises(ExportError, match="压缩比异常"):
        detect_provider(path)
    with pytest.raises(ExportError, match="压缩比异常"):
        list(registry.get("chatgpt").parse_web_export(path))


def test_size_limits(
    registry: AdapterRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_zip(tmp_path / "large.zip", {"conversations.json": CHATGPT})
    monkeypatch.setattr(exports, "MAX_ENTRY_BYTES", 1000)
    for file in (path, CHATGPT):
        with pytest.raises(ExportError, match="上限"):
            list(registry.get("chatgpt").parse_web_export(file))


def test_limits_count_what_is_read_not_what_is_claimed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(exports, "MAX_ENTRY_BYTES", 1000)
    reader = exports._LimitedReader(io.BytesIO(b"x" * 5000), exports._Budget())
    with pytest.raises(ExportError, match="上限"):
        io.BufferedReader(reader).read()
    monkeypatch.setattr(exports, "MAX_TOTAL_BYTES", 1500)
    budget = exports._Budget()
    assert io.BufferedReader(exports._LimitedReader(io.BytesIO(b"x" * 900), budget)).read()
    with pytest.raises(ExportError, match="上限"):
        io.BufferedReader(exports._LimitedReader(io.BytesIO(b"x" * 900), budget)).read()


def test_damaged_archives(registry: AdapterRegistry, tmp_path: Path, chatgpt_zip: Path) -> None:
    data = chatgpt_zip.read_bytes()
    cut = tmp_path / "cut.zip"
    cut.write_bytes(data[: len(data) // 2])
    flipped = bytearray(data)
    flipped[80:120] = bytes(40)
    broken = tmp_path / "broken.zip"
    broken.write_bytes(flipped)
    # Bit 0 of the flags marks an entry as encrypted.
    locked = bytearray(data)
    locked[6] |= 1
    locked[data.index(b"PK\x01\x02") + 8] |= 1
    encrypted = tmp_path / "encrypted.zip"
    encrypted.write_bytes(locked)
    tgz = tmp_path / "takeout.tgz"
    tgz.write_bytes(b"\x1f\x8b\x08\x00")
    for file in (cut, broken, encrypted, tgz):
        with pytest.raises(ExportError):
            detect_provider(file)
        with pytest.raises(ExportError):
            list(registry.get("chatgpt").parse_web_export(file))


def test_archive_without_conversations(registry: AdapterRegistry, tmp_path: Path) -> None:
    path = make_zip(tmp_path / "photos.zip", {"photo.jpg": b"x"})
    assert detect_provider(path) is None
    for provider in ("chatgpt", "claude", "gemini"):
        with pytest.raises(ExportError, match="没有找到"):
            list(registry.get(provider).parse_web_export(path))


def test_credential_files_are_refused(tmp_path: Path) -> None:
    file = tmp_path / "auth.json"
    file.write_text("[]", encoding="utf-8")
    with pytest.raises(ExportError):
        ExportFile(file)


def test_json_is_streamed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    records = [{"text": "长" * n, "n": n} for n in (0, 5, 50, 500)] + [1234567, "x", None]
    file = tmp_path / "file.json"
    file.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    monkeypatch.setattr(exports, "_CHUNK", 7)
    with ExportFile(file) as export:
        assert list(export.records(file.name)) == records
    for broken in ('[{"a": 1} {"b": 2}]', '[{"a": 1},', '[{"a": 1}', "[" * 100_000):
        file.write_text(broken, encoding="utf-8")
        with ExportFile(file) as export, pytest.raises(ExportError):
            list(export.records(file.name))


# --- Storing --------------------------------------------------------------------------


def counts(result: dict) -> tuple[int, int, int, int]:
    return tuple(result[key] for key in ("seen", "created", "updated", "unchanged"))


@pytest.mark.parametrize("sample", [CHATGPT, CLAUDE, GEMINI_JSON, GEMINI_HTML])
def test_importing_twice_changes_nothing(
    conn: sqlite3.Connection, registry: AdapterRegistry, tmp_path: Path, sample: Path
) -> None:
    assert counts(import_web_export(conn, registry, sample)) == (2, 2, 0, 0)
    before = conn.execute("SELECT * FROM messages ORDER BY id").fetchall()
    # The file name must not matter.
    renamed = tmp_path / "again"
    renamed.write_bytes(sample.read_bytes())
    assert counts(import_web_export(conn, registry, renamed)) == (2, 0, 0, 2)
    assert conn.execute("SELECT * FROM messages ORDER BY id").fetchall() == before


def test_newer_and_older_exports(
    conn: sqlite3.Connection, registry: AdapterRegistry, tmp_path: Path
) -> None:
    import_web_export(conn, registry, CLAUDE)
    conversation = repository.list_conversations(
        conn, repository.ConversationFilter(), limit=1, offset=0
    )[0][0]
    with transaction(conn):
        repository.set_starred(conn, conversation["id"], True)
        repository.set_tags(conn, conversation["id"], ["保留"])

    records = json.loads(CLAUDE.read_bytes())
    updated = records[1]
    updated |= {"name": "新标题", "updated_at": "2026-02-01T00:00:00Z"}
    message = {"uuid": "o3", "sender": "human", "text": "新的追问"}
    # The first message is gone from this export, but not from the vault.
    updated["chat_messages"] = [updated["chat_messages"][1], message]
    newer = tmp_path / "newer.json"
    newer.write_text(json.dumps(records), encoding="utf-8")
    assert counts(import_web_export(conn, registry, newer)) == (2, 0, 1, 1)

    def state() -> dict:
        return repository.get_conversation(conn, conversation["id"])

    after = state()
    assert [m["content"] for m in after["messages"]] == ["旧版提问", "旧版回答", "新的追问"]
    assert (after["title"], after["starred"], after["tags"]) == ("新标题", 1, ["保留"])
    assert after["origin"] == "web_export"
    assert not after["source_missing"]

    # Importing the old file again does not bring back the old state.
    assert counts(import_web_export(conn, registry, CLAUDE)) == (2, 0, 0, 2)
    assert state() == after

    # An old export can still contribute messages that are missing.
    records[1]["updated_at"] = "2026-01-05T00:00:00Z"
    records[1]["name"] = "更旧的标题"
    records[1]["chat_messages"].insert(1, {**message, "uuid": "o2b", "text": "补上的消息"})
    older = tmp_path / "older.json"
    older.write_text(json.dumps(records), encoding="utf-8")
    assert counts(import_web_export(conn, registry, older)) == (2, 0, 1, 1)
    assert [m["content"] for m in state()["messages"]] == [
        "旧版提问",
        "旧版回答",
        "补上的消息",
        "新的追问",
    ]
    assert state()["title"] == "新标题"


def test_import_does_not_disturb_the_local_sync(
    conn: sqlite3.Connection, registry: AdapterRegistry, store: ConfigStore
) -> None:
    source = SourceConfig(paths=[FIXTURES / "claude_code"])
    store.update_sources({"claude": source})
    local = sync_providers(conn, registry, store, ["claude"])[0]
    since = repository.last_successful_sync(conn, "claude")
    import_web_export(conn, registry, CLAUDE)
    assert repository.last_successful_sync(conn, "claude") == since
    again = sync_providers(conn, registry, store, ["claude"])[0]
    assert (again["status"], again["marked_missing"]) == ("success", 0)
    assert again["unchanged"] == local["created"]
    missing = conn.execute("SELECT SUM(source_missing) FROM conversations").fetchone()[0]
    assert missing == 0


def test_credential_attachments_are_dropped(
    conn: sqlite3.Connection, registry: AdapterRegistry
) -> None:
    import_web_export(conn, registry, CHATGPT)
    import_web_export(conn, registry, CLAUDE)
    names = {row[0] for row in conn.execute("SELECT filename FROM attachments")}
    assert names == {"diagram.png", "notes.txt", "chart.png", "only-a-file.pdf"}


def test_damaged_parts_are_reported(
    conn: sqlite3.Connection, registry: AdapterRegistry, tmp_path: Path
) -> None:
    good, other = json.loads(CLAUDE.read_bytes())
    file = tmp_path / "partly.json"
    secret = {"chat_messages": [{"text": "私密内容"}]}
    file.write_text(json.dumps([good, secret, other])[:-40], encoding="utf-8")
    result = import_web_export(conn, registry, file)
    assert counts(result) == (1, 1, 0, 0)
    assert result["warnings"] == 2
    assert "第 2 条" in result["detail"]
    assert "导入中断" in result["detail"]
    assert "私密内容" not in result["detail"]


# --- API and CLI ----------------------------------------------------------------------


def upload(client: TestClient, path: Path, **options: object):
    return client.post(URL, files={"file": (path.name, path.read_bytes())}, **options)


@pytest.fixture
def temp_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "temp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


def test_upload(client: TestClient, chatgpt_zip: Path, temp_dir: Path) -> None:
    response = upload(client, chatgpt_zip)
    assert response.status_code == 200
    assert response.json() == {
        "provider": "chatgpt",
        "seen": 2,
        "created": 2,
        "updated": 0,
        "unchanged": 0,
        "warnings": 0,
        "detail": None,
    }
    assert list(temp_dir.iterdir()) == []
    items = client.get("/api/v1/conversations").json()["items"]
    assert {item["origin"] for item in items} == {"web_export"}
    assert client.get("/api/v1/stats").json()["last_runs"] == []


def test_upload_with_a_provider(client: TestClient, temp_dir: Path) -> None:
    assert upload(client, CLAUDE, data={"provider": "claude"}).json()["provider"] == "claude"
    for provider in ("chatgpt", "gemini", "nope"):
        response = upload(client, CLAUDE, data={"provider": provider})
        assert response.status_code == 422
        assert isinstance(response.json()["detail"], str)
    assert list(temp_dir.iterdir()) == []


def test_upload_rejections(
    client: TestClient, tmp_path: Path, temp_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unknown = tmp_path / "unknown.txt"
    unknown.write_text("hello", encoding="utf-8")
    response = upload(client, unknown)
    assert (response.status_code, "无法识别" in response.json()["detail"]) == (422, True)
    assert client.post(URL, data={"provider": "auto"}).status_code == 422
    assert client.post(URL, content=b"x").status_code == 422

    monkeypatch.setattr(importer, "MAX_UPLOAD_BYTES", 1000)
    unknown.write_bytes(b"x" * 100_000)
    assert upload(client, unknown).status_code == 413

    def chunks():  # no Content-Length
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="f"\r\n\r\n'
        for _ in range(100):
            yield b"x" * 10_000

    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    assert client.post(URL, content=chunks(), headers=headers).status_code == 413
    assert list(temp_dir.iterdir()) == []


def test_upload_and_sync_exclude_each_other(client: TestClient, temp_dir: Path) -> None:
    with client.app.state.sync_lock:
        assert upload(client, CLAUDE).status_code == 409
    assert upload(client, CLAUDE).status_code == 200
    assert client.post("/api/v1/sync", json={"providers": ["mock"]}).status_code == 200


def test_other_websites_cannot_upload(client: TestClient) -> None:
    for origin in ("https://example.com", "null", "http://localhost.example.com"):
        assert upload(client, CLAUDE, headers={"Origin": origin}).status_code == 403
    assert client.get("/api/v1/stats").json()["total_conversations"] == 0
    for origin in ("http://127.0.0.1:8765", "http://localhost:5173"):
        assert upload(client, CLAUDE, headers={"Origin": origin}).status_code == 200


def test_cli_import(chatgpt_zip: Path, tmp_path: Path) -> None:
    run = CliRunner().invoke
    result = run(cli.cli, ["import", str(chatgpt_zip)])
    assert (result.exit_code, "created=2" in result.output) == (0, True)
    result = run(cli.cli, ["import", str(chatgpt_zip), "--provider", "chatgpt"])
    assert "unchanged=2" in result.output
    assert run(cli.cli, ["import", str(chatgpt_zip), "--provider", "claude"]).exit_code == 1
    assert run(cli.cli, ["import", str(chatgpt_zip), "--provider", "nope"]).exit_code == 2
    assert run(cli.cli, ["import", str(tmp_path / "missing.zip")]).exit_code == 2
