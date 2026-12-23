"""The scheduled sync. The system scheduler itself is never called, see conftest.py."""

from __future__ import annotations

import plistlib
import shlex
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest
from typer.testing import CliRunner

from app import cli
from app.config import ConfigStore, SourceConfig
from app.db import open_database
from app.services import schedule
from app.services.schedule import ScheduleError, append_log, build_job, current_scheduler

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
ODD = 'a & b <c> 100% $HOME "quoted" 备份'


class FakeSystem:
    """Records commands and answers like the real tools would."""

    def __init__(self) -> None:
        self.commands: list[list[str]] = []
        self.task: str | None = None
        self.loaded = False
        self.fail: str | None = None

    def __call__(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        self.commands.append(list(command))
        code, output = 0, ""
        if self.fail and self.fail in command:
            return subprocess.CompletedProcess(command, 1, "", "access denied")
        if "/Create" in command:
            self.task = Path(command[command.index("/XML") + 1]).read_text(encoding="utf-16")
        elif "/Query" in command:
            code, output = (0, self.task) if self.task else (1, "")
        elif "/Delete" in command:
            self.task = None
        elif {"bootstrap", "restart"} & set(command):
            self.loaded = True
        elif "bootout" in command:
            code, self.loaded = (0 if self.loaded else 3), False
        elif "disable" in command:
            self.loaded = False
        elif {"print", "is-active"} & set(command):
            code = 0 if self.loaded else 113
        return subprocess.CompletedProcess(command, code, output, "")


@pytest.fixture
def system(monkeypatch: pytest.MonkeyPatch) -> FakeSystem:
    fake = FakeSystem()
    monkeypatch.setattr(schedule, "run_command", fake)
    return fake


@pytest.fixture(params=["win32", "darwin", "linux"])
def platform(request: pytest.FixtureRequest) -> str:
    return request.param


def definition(platform: str, home: Path, every: int, vault: Path) -> dict[str, str]:
    env = {"HOME": str(home), "USERPROFILE": str(home), "USERNAME": "demo", "USERDOMAIN": "PC"}
    job = schedule.Job(every, ["python", "-m", "app", f"--env=AI_CHAT_VAULT_DIR={vault}"])
    plan = current_scheduler(platform, env).plan(job)
    return {file.name: content for file, content in plan.files.items()}


# --- Definitions ----------------------------------------------------------------------


def test_windows_definition(tmp_path: Path) -> None:
    vault = tmp_path / ODD
    (content,) = definition("win32", tmp_path, 45, vault).values()
    task = ElementTree.fromstring(content.partition("?>")[2])
    assert task.findtext(".//t:Interval", namespaces=NS) == "PT45M"
    assert task.findtext(".//t:UserId", namespaces=NS) == "PC\\demo"
    assert task.findtext(".//t:RunLevel", namespaces=NS) == "LeastPrivilege"
    assert task.findtext(".//t:MultipleInstancesPolicy", namespaces=NS) == "IgnoreNew"
    assert task.findtext(".//t:Command", namespaces=NS) == "python"
    arguments = task.findtext(".//t:Arguments", namespaces=NS)
    assert arguments == subprocess.list2cmdline(["-m", "app", f"--env=AI_CHAT_VAULT_DIR={vault}"])


def test_launchd_definition(tmp_path: Path) -> None:
    vault = tmp_path / ODD
    (content,) = definition("darwin", tmp_path, 45, vault).values()
    job = plistlib.loads(content.encode())
    assert job["StartInterval"] == 45 * 60
    assert job["ProgramArguments"][-1] == f"--env=AI_CHAT_VAULT_DIR={vault}"


def test_systemd_definition(tmp_path: Path) -> None:
    files = definition("linux", tmp_path, 45, Path("/data") / ODD)
    assert "OnUnitActiveSec=45min\n" in files["ai-chat-backup-manager.timer"]
    line = next(
        line
        for line in files["ai-chat-backup-manager.service"].splitlines()
        if line.startswith("ExecStart=")
    )
    # systemd expands $ and %, everything else is quoted like in a shell.
    assert "$$HOME" in line
    assert "100%%" in line
    words = shlex.split(line.removeprefix("ExecStart=").replace("$$", "$").replace("%%", "%"))
    assert words[-1] == f"--env=AI_CHAT_VAULT_DIR={Path('/data') / ODD}"


def test_xdg_config_home_is_respected(tmp_path: Path) -> None:
    env = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "xdg")}
    plan = current_scheduler("linux", env).plan(schedule.Job(60, ["python"]))
    assert {file.parent for file in plan.files} == {tmp_path / "xdg" / "systemd" / "user"}


def test_unsupported_platform() -> None:
    with pytest.raises(ScheduleError, match="not supported"):
        current_scheduler("freebsd14")


# --- The job --------------------------------------------------------------------------


def test_job_carries_the_settings_in_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_HOME", "~/codex")
    monkeypatch.setenv("UNRELATED_SECRET", "hidden")
    command = build_job(ConfigStore(), 60).command
    assert command[1:6] == ["-P", "-m", "app", "schedule", "run"]
    assert command[6:] == [
        f"--env=AI_CHAT_VAULT_DIR={tmp_path / 'test-vault'}",
        f"--env=CODEX_HOME={tmp_path / 'home' / 'codex'}",
    ]


def test_job_names_the_vault_even_without_the_variable(
    isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AI_CHAT_VAULT_DIR")
    command = build_job(ConfigStore(), 60).command
    assert command[-1] == f"--env=AI_CHAT_VAULT_DIR={isolated_home / 'AIChatVault'}"


def test_windows_uses_the_windowless_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python.exe"))
    assert schedule.python_executable("win32") == str(tmp_path / "python.exe")
    (tmp_path / "pythonw.exe").touch()
    assert schedule.python_executable("win32") == str(tmp_path / "pythonw.exe")
    assert schedule.python_executable("linux") == str(tmp_path / "python.exe")


@pytest.mark.parametrize("every", [0, 4, 1441])
def test_unreasonable_intervals(every: int) -> None:
    with pytest.raises(ScheduleError):
        build_job(ConfigStore(), every)
    for command in ("show", "install"):
        arguments = ["schedule", command, "--every", str(every)]
        assert CliRunner().invoke(cli.cli, arguments).exit_code == 2


def test_control_characters_are_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AI_CHAT_VAULT_DIR", f"{tmp_path}\nExecStart=other")
    with pytest.raises(ScheduleError, match="control characters"):
        build_job(ConfigStore(), 60)


# --- Installing -----------------------------------------------------------------------


@pytest.fixture
def cli_platform(platform: str, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(schedule, "current_scheduler", lambda: current_scheduler(platform))
    return platform


def test_life_cycle(
    cli_platform: str, system: FakeSystem, isolated_home: Path, tmp_path: Path
) -> None:
    def run(*arguments: str) -> str:
        result = CliRunner().invoke(cli.cli, ["schedule", *arguments])
        assert result.exit_code == 0, result.output
        return result.output

    assert "Not installed" in run("status")
    assert "Not installed" in run("remove")
    assert "every 30 minutes" in run("install", "--every", "30")
    assert (tmp_path / "test-vault" / "vault.db").is_file()
    output = run("status")
    assert "active, every 30 minutes" in output
    assert "not active" not in output
    assert "none yet" in output
    run("install", "--every", "90")
    assert "active, every 90 minutes" in run("status")
    system.loaded = False
    if cli_platform != "win32":
        assert "not active" in run("status")
    run("remove")
    assert "Not installed" in run("status")
    assert not [file for file in isolated_home.rglob("*") if file.is_file()]
    assert (tmp_path / "test-vault" / "vault.db").is_file()


def test_show_changes_nothing(
    cli_platform: str, isolated_home: Path, tmp_path: Path
) -> None:  # and calls nothing, see conftest.py
    result = CliRunner().invoke(cli.cli, ["schedule", "show"])
    assert result.exit_code == 0
    assert "AI_CHAT_VAULT_DIR" in result.output
    assert "Nothing has been changed" in result.output
    assert not list(isolated_home.iterdir())
    assert not (tmp_path / "test-vault").exists()


def test_failures_are_reported(platform: str, system: FakeSystem) -> None:
    system.fail = {"win32": "/Create", "darwin": "bootstrap", "linux": "enable"}[platform]
    with pytest.raises(ScheduleError, match="access denied"):
        current_scheduler(platform).install(build_job(ConfigStore(), 60))


# --- Running --------------------------------------------------------------------------


def test_log_rotation(tmp_path: Path) -> None:
    folder = tmp_path / "vault"
    folder.mkdir()
    for number in range(30):
        append_log(folder, [f"entry {number}"], limit=200)
    assert {file.name for file in folder.iterdir()} == {"sync.log", "sync.log.1"}
    assert all(file.stat().st_size < 260 for file in folder.iterdir())
    assert schedule.last_log_line(folder).endswith("entry 29")


def scheduled_run(vault: Path, **settings: Path) -> int:
    options = [f"--env=AI_CHAT_VAULT_DIR={vault}"]
    options += [f"--env={name}={value}" for name, value in settings.items()]
    result = CliRunner().invoke(cli.cli, ["schedule", "run", *options])
    assert result.output == ""
    return result.exit_code


def test_scheduled_run_writes_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    monkeypatch.setenv("AI_CHAT_ENABLE_MOCK", "1")
    monkeypatch.delenv("AI_CHAT_VAULT_DIR")
    config = tmp_path / "elsewhere.toml"
    ConfigStore(config).update_sources({"mock": SourceConfig(paths=[source])})
    vault = tmp_path / "scheduled vault"
    open_database(vault / "vault.db").close()
    # Registers the variables with monkeypatch, so that the command cannot leak them.
    for name in ("AI_CHAT_VAULT_DIR", "AI_CHAT_CONFIG_FILE"):
        monkeypatch.setenv(name, "")
    assert scheduled_run(vault, AI_CHAT_CONFIG_FILE=config) == 0
    log = (vault / "sync.log").read_text(encoding="utf-8")
    assert "mock     " in log
    assert "created=2" in log


def test_scheduled_run_does_not_create_a_vault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert scheduled_run(tmp_path / "unplugged") == 1
    assert not (tmp_path / "unplugged").exists()
    result = CliRunner().invoke(cli.cli, ["schedule", "run", "--env=PATH=x"])
    assert result.exit_code == 2


def test_scheduled_run_logs_a_crash(tmp_path: Path) -> None:
    vault = tmp_path / "test-vault"
    vault.mkdir()
    (vault / "vault.db").write_bytes(b"not a database, but long enough" * 40)
    assert scheduled_run(vault) == 1
    assert "failed: DatabaseError" in (vault / "sync.log").read_text(encoding="utf-8")


def test_module_starts_without_a_console(tmp_path: Path) -> None:
    """The real command line, with the interpreter the job would use."""
    vault = tmp_path / "real vault"
    open_database(vault / "vault.db").close()
    command = [schedule.python_executable(), "-P", "-m", "app", "schedule", "run"]
    done = subprocess.run([*command, f"--env=AI_CHAT_VAULT_DIR={vault}"], timeout=60, cwd=tmp_path)
    assert done.returncode == 0
    assert "skipped" in (vault / "sync.log").read_text(encoding="utf-8")
