"""Command line interface."""

from __future__ import annotations

import contextlib
import os
import socket
import sys
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

import typer
import uvicorn

from app.adapters import default_registry
from app.adapters.exports import ExportError
from app.config import ConfigError, ConfigStore
from app.db import open_database, schema_version
from app.db.connection import SchemaError
from app.frontend import default_dist
from app.security import redact_text
from app.services import maintenance, schedule
from app.services.importer import AUTO, WEB_PROVIDERS, import_web_export
from app.services.maintenance import MaintenanceError
from app.services.schedule import ScheduleError
from app.services.sync import effective_paths, sync_providers

_COUNTS = ("seen", "created", "updated", "unchanged", "marked_missing", "warnings")

cli = typer.Typer(no_args_is_help=True, help="Local-first vault for AI chat history.")


class _Server(uvicorn.Server):
    """Opens a page in the browser as soon as the port accepts connections."""

    def __init__(self, config: uvicorn.Config, page: str | None) -> None:
        super().__init__(config)
        self._page = page

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started and self._page:
            # Some browsers only return control when they are closed.
            threading.Thread(target=webbrowser.open, args=(self._page,), daemon=True).start()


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
def serve(
    port: Annotated[int, typer.Option(help="Port on 127.0.0.1")] = 8765,
    open_browser: Annotated[
        bool, typer.Option("--open", help="Open the web interface in your browser")
    ] = False,
) -> None:
    """Start the API and the web interface."""
    url = f"http://127.0.0.1:{port}"
    typer.echo(f"AI Chat Backup Manager: {url}")
    has_interface = default_dist() is not None
    if not has_interface:
        typer.echo(
            "The web interface is missing, only the API is available. Install the .whl file from "
            "the GitHub releases page, or run `npm ci` and `npm run build` in frontend/.",
            err=True,
        )
    config = uvicorn.Config("app.main:create_app", factory=True, host="127.0.0.1", port=port)
    server = _Server(config, url if open_browser and has_interface else None)
    with contextlib.suppress(KeyboardInterrupt):
        server.run()
    if not server.started:
        sys.exit(3)  # like uvicorn.run


@cli.command()
def sources() -> None:
    """Show which directories a sync would read."""
    store = ConfigStore()
    for adapter in default_registry():
        source = store.source(adapter.provider_id)
        paths = effective_paths(adapter, source)
        state = "" if source.enabled else " (disabled)"
        typer.echo(f"{adapter.provider_id}{state}: {', '.join(map(str, paths)) or 'none found'}")


def _describe(runs: list[dict[str, Any]]) -> list[str]:
    lines = []
    for run in runs:
        started, finished = (
            datetime.fromisoformat(run[key]) for key in ("started_at", "finished_at")
        )
        counts = "  ".join(f"{key}={run[key]}" for key in _COUNTS)
        seconds = (finished - started).total_seconds()
        lines.append(f"{run['provider']:<8} {run['status']:<8} {counts}  time={seconds:.1f}s")
        lines += [f"  - {line}" for line in (run["detail"] or "").splitlines()]
    return lines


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
    for line in _describe(runs):
        typer.echo(line)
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


@cli.command()
def verify(
    file: Annotated[
        Path | None, typer.Argument(help="A snapshot to check instead of the vault")
    ] = None,
) -> None:
    """Check the vault without changing it. Exits with 1 if something is wrong."""
    health = maintenance.verify_vault(file or ConfigStore().database_path())
    typer.echo(f"Vault:         {health.path} ({health.size_bytes / 1024 / 1024:.1f} MB)")
    typer.echo(f"Schema:        {health.schema}")
    typer.echo(f"Conversations: {health.conversations}")
    typer.echo(f"Messages:      {health.messages} ({health.indexed_messages} indexed)")
    for problem in health.problems:
        typer.echo(f"  - {problem}", err=True)
    typer.echo(f"Result:        {'healthy' if health.healthy else 'PROBLEMS FOUND'}")
    if not health.healthy:
        raise typer.Exit(1)


@cli.command()
def snapshot(
    dest_path: Annotated[Path, typer.Argument(help="A new file, or an existing folder")],
) -> None:
    """Copy the vault into one consistent file, even while it is in use."""
    path = maintenance.snapshot_vault(ConfigStore().database_path(), dest_path)
    typer.echo(f"Snapshot ready: {path} ({path.stat().st_size / 1024 / 1024:.1f} MB)")
    typer.echo("It holds your complete history in plain text. Keep it somewhere safe.")


# --- Scheduled sync -------------------------------------------------------------------

schedule_cli = typer.Typer(no_args_is_help=True, help="Sync silently at a fixed interval.")
cli.add_typer(schedule_cli, name="schedule")

Every = Annotated[
    int,
    typer.Option(min=schedule.MIN_MINUTES, max=schedule.MAX_MINUTES, help="Minutes between syncs"),
]


@schedule_cli.command("show")
def schedule_show(every: Every = 60) -> None:
    """Print what `install` would do. Changes nothing."""
    scheduler = schedule.current_scheduler()
    plan = scheduler.plan(schedule.build_job(ConfigStore(), every))
    typer.echo(f"# {scheduler.name}, every {every} minutes. Nothing has been changed.")
    for file, content in plan.files.items():
        typer.echo(f"\n# File: {file}\n{content.rstrip()}")
    typer.echo("\n# Commands:")
    for command in plan.commands:
        typer.echo(schedule.format_command(command))
    for note in plan.notes:
        typer.echo(f"\n# {note}")


@schedule_cli.command("install")
def schedule_install(every: Every = 60) -> None:
    """Install the job for the current user, or replace the one that is there."""
    store = ConfigStore()
    scheduler = schedule.current_scheduler()
    job = schedule.build_job(store, every)
    open_database(store.database_path()).close()  # the job never creates a vault itself
    scheduler.install(job)
    typer.echo(f"Installed with {scheduler.name}: a sync every {every} minutes")
    typer.echo(f"Log: {store.vault_dir() / schedule.LOG_FILENAME}")


@schedule_cli.command("status")
def schedule_status() -> None:
    """Show whether the job is installed and what it did last."""
    scheduler = schedule.current_scheduler()
    status = scheduler.status()
    if not status.installed:
        typer.echo("Not installed")
        return
    interval = f"every {status.every} minutes" if status.every else "unknown interval"
    state = "active" if status.active else "installed, but not active"
    typer.echo(f"{scheduler.name}: {state}, {interval}")
    last = schedule.last_log_line(ConfigStore().vault_dir())
    typer.echo(f"Last entry in {schedule.LOG_FILENAME}: {last or 'none yet'}")


@schedule_cli.command("remove")
def schedule_remove() -> None:
    """Remove the job. The vault and its log stay."""
    scheduler = schedule.current_scheduler()
    if not scheduler.status().installed:
        typer.echo("Not installed")
        return
    scheduler.remove()
    typer.echo("Removed. The vault was not touched.")


@schedule_cli.command("run", hidden=True)
def schedule_run(
    env: Annotated[list[str] | None, typer.Option(help="NAME=VALUE, set by `install`")] = None,
) -> None:
    """What the scheduled job executes: one sync whose result goes to the log."""
    for item in env or []:
        name, separator, value = item.partition("=")
        if not separator or name not in schedule.FORWARDED:
            raise typer.BadParameter(f"unexpected setting: {name}")
        os.environ[name] = value
    store = ConfigStore()
    path = store.database_path()
    if not path.is_file():
        # Probably a drive that is not connected. A new, empty vault would only confuse.
        raise typer.Exit(1)
    try:
        conn = open_database(path)
        try:
            runs = sync_providers(conn, default_registry(), store)
        finally:
            conn.close()
        lines, failed = _describe(runs), any(run["status"] == "failed" for run in runs)
    except Exception as exc:  # nobody sees a traceback here
        lines, failed = [f"failed: {redact_text(f'{type(exc).__name__}: {exc}')}"], True
    schedule.append_log(path.parent, lines)
    if failed:
        raise typer.Exit(1)


def main() -> None:
    try:
        cli()
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise SystemExit(2) from exc
    except (MaintenanceError, SchemaError, ScheduleError) as exc:
        typer.echo(str(exc), err=True)
        raise SystemExit(1) from exc
