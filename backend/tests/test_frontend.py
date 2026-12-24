"""Where the interface comes from, and how `serve` starts it."""

from __future__ import annotations

import socket
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from app import cli, frontend
from app.main import create_app


@pytest.fixture
def dists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """The folders of a checkout and of the package, both without a build."""
    folders = (tmp_path / "source", tmp_path / "packaged")
    monkeypatch.setattr(frontend, "SOURCE_DIST", folders[0])
    monkeypatch.setattr(frontend, "PACKAGED_DIST", folders[1])
    return folders


def build(dist: Path) -> None:
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(f"<title>{dist.name}</title>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("1", encoding="utf-8")


def page() -> tuple[int, str]:
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        response = client.get("/")
        return response.status_code, response.text


def test_a_build_in_the_checkout_comes_before_the_packaged_one(dists: tuple[Path, Path]) -> None:
    source, packaged = dists
    assert frontend.default_dist() is None
    assert page()[0] == 404
    build(packaged)
    assert page() == (200, "<title>packaged</title>")
    source.mkdir()  # a folder without a finished build does not count
    assert page() == (200, "<title>packaged</title>")
    (source / "index.html").write_text("<title>source</title>", encoding="utf-8")
    assert page() == (200, "<title>source</title>")


def test_scripts_have_the_right_type_whatever_the_system_says(
    dists: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    build(dists[1])
    monkeypatch.setattr("starlette.responses.guess_type", lambda _: ("text/plain", None))
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        script = client.get("/assets/app.js")
    assert script.headers["content-type"].startswith("text/javascript")


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch):
    """Run the real command until a page is opened, or until the server is up."""
    opened: list[tuple[str, int]] = []
    servers: list[cli._Server] = []

    class Server(cli._Server):
        async def startup(self, sockets=None) -> None:
            servers.append(self)
            await super().startup(sockets=sockets)
            self.should_exit = self._page is None

    def open_page(url: str) -> bool:
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                opened.append((url, response.status))
        finally:
            servers[0].should_exit = True
        return True

    monkeypatch.setattr(cli, "_Server", Server)
    monkeypatch.setattr(cli.webbrowser, "open", open_page)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    def run(*options: str):
        result = CliRunner().invoke(cli.cli, ["serve", "--port", str(port), *options])
        return result, opened, f"http://127.0.0.1:{port}"

    return run


def test_open_waits_until_the_page_can_be_loaded(dists: tuple[Path, Path], serve) -> None:
    build(dists[1])
    result, opened, url = serve("--open")
    assert result.exit_code == 0, result.output
    assert opened == [(url, 200)]
    assert "missing" not in result.output


def test_no_browser_is_opened_by_default(dists: tuple[Path, Path], serve) -> None:
    build(dists[1])
    result, opened, _ = serve()
    assert (result.exit_code, opened) == (0, [])


def test_a_missing_interface_is_explained(dists: tuple[Path, Path], serve) -> None:
    result, opened, _ = serve("--open")
    assert (result.exit_code, opened) == (0, [])
    assert ".whl" in result.output
    assert "npm run build" in result.output


def test_a_taken_port_is_a_failure(dists: tuple[Path, Path], monkeypatch) -> None:
    build(dists[1])
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: pytest.fail(f"opened {url}"))
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = str(other.getsockname()[1])
        assert CliRunner().invoke(cli.cli, ["serve", "--port", port, "--open"]).exit_code != 0
