"""Receiving a large file without holding it in memory."""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.types import Message

_FORM_OVERHEAD = 64 * 1024


@asynccontextmanager
async def receive_upload(request: Request, limit: int) -> AsyncIterator[tuple[Path, str]]:
    """Yield the uploaded `file` as a temporary path, and the `provider` field.

    The form parser spools the body to disk and counts nothing, so the size is checked on
    the way in. Every temporary file is gone when the block ends, whatever happened.
    """
    too_large = HTTPException(
        413,
        f"文件超过 {limit // 1024 // 1024} MB 上限。可以改用命令行 ai-chat-backup import 导入，"
        "或只上传压缩包里的 conversations.json",
    )
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit + _FORM_OVERHEAD:
        raise too_large
    received = 0

    async def receive() -> Message:
        nonlocal received
        message = await request.receive()
        received += len(message.get("body", b""))
        if received > limit + _FORM_OVERHEAD:
            raise too_large
        return message

    async with Request(request.scope, receive).form(max_files=1, max_fields=5) as form:
        file, provider = form.get("file"), form.get("provider", "auto")
        if not isinstance(file, UploadFile) or not isinstance(provider, str):
            raise HTTPException(422, "请选择要导入的文件")
        # A folder of its own, since Windows cannot reopen a file that is still open.
        folder = Path(tempfile.mkdtemp(prefix="ai-chat-import-"))
        try:
            path = folder / "export"
            await run_in_threadpool(_copy, file, path)
            yield path, provider
        finally:
            await run_in_threadpool(shutil.rmtree, folder, ignore_errors=True)


def _copy(file: UploadFile, path: Path) -> None:
    with path.open("wb") as target:
        shutil.copyfileobj(file.file, target, 1024 * 1024)
