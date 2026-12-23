"""A recurring sync, run by the scheduler of the operating system for the current user.

Windows uses the Task Scheduler, macOS launchd and Linux `systemd --user`. The job starts
`python -m app schedule run`, which syncs and writes the result to `sync.log` in the vault.
"""

from __future__ import annotations

import getpass
import os
import plistlib
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from app.config import ENV_CONFIG_FILE, ENV_VAULT_DIR, ConfigStore, expand_path, home_dir

NAME = "ai-chat-backup-manager"
TITLE = "AI Chat Backup Manager sync"
LOG_FILENAME = "sync.log"
MAX_LOG_BYTES = 1024 * 1024
MIN_MINUTES, MAX_MINUTES = 5, 24 * 60

# A scheduled job does not see variables that were only set in a terminal.
FORWARDED = (ENV_VAULT_DIR, ENV_CONFIG_FILE, "CLAUDE_CONFIG_DIR", "CODEX_HOME")


class ScheduleError(RuntimeError):
    """The job could not be read or changed. The text is meant for the user."""


@dataclass(frozen=True)
class Job:
    every: int
    command: list[str]


@dataclass(frozen=True)
class Plan:
    """Everything an installation does: files to write, then commands to run."""

    files: dict[Path, str]
    commands: list[list[str]]
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Status:
    installed: bool
    active: bool = False
    every: int | None = None


def run_command(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """The only place that touches the system scheduler. Tests replace it."""
    encoding = "oem" if sys.platform == "win32" else "utf-8"
    try:
        return subprocess.run(  # an argument list, never a shell
            list(command), capture_output=True, encoding=encoding, errors="replace", timeout=60
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ScheduleError(f"Cannot run {command[0]}: {exc}") from exc


def _checked(command: Sequence[str]) -> None:
    result = run_command(command)
    if result.returncode:
        message = (result.stderr or result.stdout or "").strip()
        raise ScheduleError(f"{command[0]} failed with code {result.returncode}: {message}")


# --- The job --------------------------------------------------------------------------


def python_executable(platform: str | None = None) -> str:
    """The interpreter of this installation, on Windows the one without a console window."""
    executable = Path(sys.executable)
    if (platform or sys.platform) == "win32":
        windowless = executable.with_name("pythonw.exe")
        if windowless.is_file():
            executable = windowless
    return str(executable)


def job_environment(store: ConfigStore, env: Mapping[str, str] | None = None) -> dict[str, str]:
    """The settings in effect now, with absolute paths. The vault is always among them."""
    env = os.environ if env is None else env
    values = {ENV_VAULT_DIR: str(store.vault_dir())}
    for name in FORWARDED[1:]:
        if env.get(name):
            values[name] = str(Path(os.path.abspath(expand_path(env[name], env))))  # noqa: PTH100
    return values


def build_job(store: ConfigStore, every: int, platform: str | None = None) -> Job:
    if not MIN_MINUTES <= every <= MAX_MINUTES:
        raise ScheduleError(f"The interval must be {MIN_MINUTES} to {MAX_MINUTES} minutes")
    settings = [f"--env={name}={value}" for name, value in job_environment(store).items()]
    for value in settings:
        if re.search(r"[\x00-\x1f]", value):
            raise ScheduleError("A path contains control characters and cannot be scheduled")
    # -P keeps the working directory off the import path.
    command = [python_executable(platform), "-P", "-m", "app", "schedule", "run", *settings]
    return Job(every, command)


# --- Windows --------------------------------------------------------------------------

_TASK_XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>{title}</Description>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <Repetition>
        <Interval>PT{every}M</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <StartBoundary>{start}</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <ExecutionTimeLimit>PT2H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{command}</Command>
      <Arguments>{arguments}</Arguments>
    </Exec>
  </Actions>
</Task>
"""


class WindowsScheduler:
    name = "Windows Task Scheduler"

    def __init__(self, env: Mapping[str, str]) -> None:
        self._env = env

    def _definition(self, job: Job) -> str:
        user = self._env.get("USERNAME") or getpass.getuser()
        if domain := self._env.get("USERDOMAIN"):
            user = f"{domain}\\{user}"
        return _TASK_XML.format(
            title=escape(TITLE),
            every=job.every,
            # In the past, so the first run comes within one interval of the installation.
            start=datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).isoformat(),
            user=escape(user),
            command=escape(job.command[0]),
            arguments=escape(subprocess.list2cmdline(job.command[1:])),
        )

    def plan(self, job: Job) -> Plan:
        file = Path(tempfile.gettempdir()) / f"{NAME}.xml"
        return Plan(
            files={file: self._definition(job)},
            commands=[["schtasks", "/Create", "/TN", NAME, "/XML", str(file), "/F"]],
            notes=["The XML file is only needed for the installation and deleted afterwards."],
        )

    def install(self, job: Job) -> None:
        with tempfile.TemporaryDirectory(prefix=f"{NAME}-") as folder:
            file = Path(folder) / "task.xml"
            file.write_text(self._definition(job), encoding="utf-16")
            _checked(["schtasks", "/Create", "/TN", NAME, "/XML", str(file), "/F"])

    def status(self) -> Status:
        result = run_command(["schtasks", "/Query", "/TN", NAME, "/XML"])
        if result.returncode:
            return Status(installed=False)
        interval = re.search(r"<Interval>PT(?:(\d+)H)?(?:(\d+)M)?</Interval>", result.stdout)
        settings = result.stdout.partition("<Settings>")[2]
        return Status(
            installed=True,
            active="<Enabled>false</Enabled>" not in settings,
            every=int(interval[1] or 0) * 60 + int(interval[2] or 0) if interval else None,
        )

    def remove(self) -> None:
        _checked(["schtasks", "/Delete", "/TN", NAME, "/F"])


# --- macOS ----------------------------------------------------------------------------


class LaunchdScheduler:
    name = "launchd"

    def __init__(self, env: Mapping[str, str]) -> None:
        self._file = home_dir(env, "darwin") / "Library" / "LaunchAgents" / f"{NAME}.plist"
        self._domain = f"gui/{os.getuid() if hasattr(os, 'getuid') else 0}"

    def plan(self, job: Job) -> Plan:
        content = plistlib.dumps(
            {
                "Label": NAME,
                "ProgramArguments": job.command,
                "StartInterval": job.every * 60,
                "RunAtLoad": True,
                "ProcessType": "Background",
            },
            sort_keys=False,
        ).decode("utf-8")
        command = ["launchctl", "bootstrap", self._domain, str(self._file)]
        return Plan(files={self._file: content}, commands=[command])

    def install(self, job: Job) -> None:
        self._unload()  # an earlier version
        _write_and_run(self.plan(job))

    def _loaded(self) -> bool:
        return run_command(["launchctl", "print", f"{self._domain}/{NAME}"]).returncode == 0

    def _unload(self) -> None:
        run_command(["launchctl", "bootout", f"{self._domain}/{NAME}"])  # fails if not loaded
        for _ in range(20):  # it returns before the job is gone, and a new one would fail
            if not self._loaded():
                return
            time.sleep(0.25)

    def status(self) -> Status:
        if not self._file.is_file():
            return Status(installed=False)
        try:
            seconds = plistlib.loads(self._file.read_bytes()).get("StartInterval")
        except (plistlib.InvalidFileException, ValueError, AttributeError) as exc:
            raise ScheduleError(f"{self._file} is damaged, please install it again") from exc
        every = seconds // 60 if isinstance(seconds, int) else None
        return Status(installed=True, active=self._loaded(), every=every)

    def remove(self) -> None:
        self._unload()
        self._file.unlink(missing_ok=True)


# --- Linux ----------------------------------------------------------------------------


def _systemd_quote(value: str) -> str:
    for character, replacement in (("\\", "\\\\"), ('"', '\\"'), ("%", "%%"), ("$", "$$")):
        value = value.replace(character, replacement)
    return f'"{value}"'


class SystemdScheduler:
    name = "systemd --user"

    def __init__(self, env: Mapping[str, str]) -> None:
        base = Path(env["XDG_CONFIG_HOME"]) if env.get("XDG_CONFIG_HOME") else None
        folder = (base or home_dir(env, "linux") / ".config") / "systemd" / "user"
        self._service = folder / f"{NAME}.service"
        self._timer = folder / f"{NAME}.timer"

    def plan(self, job: Job) -> Plan:
        service = (
            f"[Unit]\nDescription={TITLE}\n\n"
            "[Service]\nType=oneshot\nNice=10\n"
            f"ExecStart={' '.join(map(_systemd_quote, job.command))}\n"
        )
        timer = (
            f"[Unit]\nDescription={TITLE}\n\n"
            f"[Timer]\nOnActiveSec=1min\nOnUnitActiveSec={job.every}min\n\n"
            "[Install]\nWantedBy=timers.target\n"
        )
        return Plan(
            files={self._service: service, self._timer: timer},
            commands=[
                ["systemctl", "--user", "daemon-reload"],
                ["systemctl", "--user", "enable", self._timer.name],
                ["systemctl", "--user", "restart", self._timer.name],
            ],
            notes=["It runs while you are logged in. `loginctl enable-linger` removes that limit."],
        )

    def install(self, job: Job) -> None:
        _write_and_run(self.plan(job))

    def status(self) -> Status:
        if not self._timer.is_file():
            return Status(installed=False)
        every = re.search(
            r"^OnUnitActiveSec=(\d+)min$", self._timer.read_text(encoding="utf-8"), re.MULTILINE
        )
        active = run_command(["systemctl", "--user", "is-active", self._timer.name])
        return Status(
            installed=True,
            active=active.returncode == 0,
            every=int(every[1]) if every else None,
        )

    def remove(self) -> None:
        _checked(["systemctl", "--user", "disable", "--now", self._timer.name])
        self._timer.unlink(missing_ok=True)
        self._service.unlink(missing_ok=True)
        run_command(["systemctl", "--user", "daemon-reload"])


def _write_and_run(plan: Plan) -> None:
    try:
        for file, content in plan.files.items():
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise ScheduleError(f"Cannot write the job definition: {exc}") from exc
    for command in plan.commands:
        _checked(command)


Scheduler = WindowsScheduler | LaunchdScheduler | SystemdScheduler


def current_scheduler(
    platform: str | None = None, env: Mapping[str, str] | None = None
) -> Scheduler:
    platform = platform or sys.platform
    env = os.environ if env is None else env
    if platform == "win32":
        return WindowsScheduler(env)
    if platform == "darwin":
        return LaunchdScheduler(env)
    if platform.startswith("linux"):
        return SystemdScheduler(env)
    raise ScheduleError(f"Scheduling is not supported on {platform}")


def format_command(command: Sequence[str], platform: str | None = None) -> str:
    if (platform or sys.platform) == "win32":
        return subprocess.list2cmdline(command)
    return shlex.join(command)


# --- The log --------------------------------------------------------------------------


def append_log(folder: Path, lines: Sequence[str], *, limit: int = MAX_LOG_BYTES) -> None:
    """Append to `sync.log`. A full log is kept once more as `sync.log.1`."""
    log = folder / LOG_FILENAME
    if log.is_file() and log.stat().st_size >= limit:
        log.replace(folder / f"{LOG_FILENAME}.1")
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    with log.open("a", encoding="utf-8", newline="\n") as handle:
        handle.writelines(f"{stamp} {line}\n" for line in lines)


def last_log_line(folder: Path) -> str | None:
    log = folder / LOG_FILENAME
    if not log.is_file():
        return None
    with log.open("rb") as handle:
        handle.seek(max(0, log.stat().st_size - 8192))
        lines = handle.read().decode("utf-8", "replace").splitlines()
    # Details of a run are indented; the summaries say more.
    return next((line for line in reversed(lines) if line and "   - " not in line), None)
