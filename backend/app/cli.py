"""Command line interface."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer
import uvicorn

from app.adapters import default_registry
from app.adapters.exports import ExportError
from app.config import ConfigError, ConfigStore
from app.db import open_database, schema_version
from app.services.importer import AUTO, WEB_PROVIDERS, import_web_export
from app.services.sync import effective_paths, sync_providers

_COUNTS = ("seen", "created", "updated", "unchanged", "marked_missing", "warnings")

cli = typer.Typer(no_args_is_help=True, help="Local-first vault for AI chat history.")


@cli.command()
def init() -> None:
    """Create the vault, or bring an existing one up to date."""
    path = ConfigStore().database_path()
    conn = open_database(path)
    try:
        typer.echo(f"Vault ready: {path} (schema {schema_version(conn)})")
    finally:
        conn.close()


@cli.command()
def serve(port: Annotated[int, typer.Option(help="Port on 127.0.0.1")] = 8765) -> None:
    """Start the API and, once it has been built, the web interface."""
    typer.echo(f"AI Chat Backup Manager: http://127.0.0.1:{port}")
    uvicorn.run("app.main:create_app", factory=True, host="127.0.0.1", port=port)


@cli.command()
def sources() -> None:
    """Show which directories a sync would read."""
    store = ConfigStore()
    for adapter in default_registry():
        source = store.source(adapter.provider_id)
        paths = effective_paths(adapter, source)
        state = "" if source.enabled else " (disabled)"
        typer.echo(f"{adapter.provider_id}{state}: {', '.join(map(str, paths)) or 'none found'}")


@cli.command()
def sync(
    provider: Annotated[
        list[str] | None, typer.Option(help="Repeat for several; default is all")
    ] = None,
) -> None:
    """Archive new and changed conversations."""
    registry = default_registry()
    if unknown := [name for name in provider or [] if name not in registry]:
        raise typer.BadParameter(f"unknown provider: {', '.join(unknown)}")
    store = ConfigStore()
    conn = open_database(store.database_path())
    try:
        runs = sync_providers(conn, registry, store, provider or None)
    finally:
        conn.close()
    for run in runs:
        started, finished = (
            datetime.fromisoformat(run[key]) for key in ("started_at", "finished_at")
        )
        counts = "  ".join(f"{key}={run[key]}" for key in _COUNTS)
        seconds = (finished - started).total_seconds()
        typer.echo(f"{run['provider']:<8} {run['status']:<8} {counts}  time={seconds:.1f}s")
        for line in (run["detail"] or "").splitlines():
            typer.echo(f"  - {line}")
    if any(run["status"] == "failed" for run in runs):
        raise typer.Exit(1)


@cli.command("import")
def import_web(
    file: Annotated[Path, typer.Argument(help="A .zip, or the .json or .html file inside it")],
    provider: Annotated[
        str, typer.Option(help=f"One of: {', '.join((AUTO, *WEB_PROVIDERS))}")
    ] = AUTO,
) -> None:
    """Import a data export downloaded from ChatGPT, Claude or Google Takeout."""
    if provider not in (AUTO, *WEB_PROVIDERS):
        raise typer.BadParameter(f"unknown provider: {provider}")
    if not file.is_file():
        raise typer.BadParameter(f"file not found: {file}")
    conn = open_database(ConfigStore().database_path())
    try:
        result = import_web_export(conn, default_registry(), file, provider)
    except ExportError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    finally:
        conn.close()
    keys = ("seen", "created", "updated", "unchanged", "warnings")
    typer.echo(f"{result['provider']:<8} " + "  ".join(f"{key}={result[key]}" for key in keys))
    for line in (result["detail"] or "").splitlines():
        typer.echo(f"  - {line}")


def main() -> None:
    try:
        cli()
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise SystemExit(2) from exc
