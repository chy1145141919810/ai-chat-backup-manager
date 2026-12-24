"""Install a wheel into a new environment outside the repository and check that it works.

    python scripts/smoke_test_wheel.py backend/dist/ai_chat_backup_manager-*.whl

The vault and the settings are temporary. No source folder is read.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import venv
from pathlib import Path

POLICY = ("default-src 'self'", "object-src 'none'", "base-uri 'none'", "frame-ancestors 'none'")


def get(url: str) -> tuple[str, dict[str, str]]:
    """The body and the headers. Raises for any status but success."""
    with urllib.request.urlopen(url, timeout=10) as response:
        assert response.status == 200, f"{url}: {response.status}"
        return response.read().decode(), {k.lower(): v for k, v in response.headers.items()}


def wait_for(url: str, server: subprocess.Popen[bytes]) -> None:
    for _ in range(150):
        assert server.poll() is None, "the server stopped"
        try:
            get(url)
            return
        except OSError:
            time.sleep(0.2)
    raise AssertionError("the server did not start")


def check_pages(base: str) -> None:
    page, headers = get(f"{base}/")
    assert page.lstrip().lower().startswith("<!doctype html>") and 'id="root"' in page
    policy = headers["content-security-policy"]
    assert all(rule in policy for rule in POLICY), policy
    assert headers["x-content-type-options"] == "nosniff"
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', page)
    assert any(path.endswith(".js") for path in assets), "the page loads no script"
    for path in assets:
        _, headers = get(base + path)
        expected = "text/javascript" if path.endswith(".js") else "text/css"
        assert headers["content-type"].startswith(expected), (path, headers["content-type"])
    assert json.loads(get(f"{base}/api/v1/health")[0])["status"] == "ok"
    assert json.loads(get(f"{base}/api/v1/stats")[0])["total_conversations"] == 0


def main() -> None:
    [wheel] = [Path(name).resolve() for name in sys.argv[1:]]
    # The server may still hold its files for a moment on Windows.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        place = Path(folder).resolve()
        venv.create(place / "venv", with_pip=True)
        scripts = place / "venv" / ("Scripts" if os.name == "nt" else "bin")
        python = str(scripts / "python")
        environment = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        environment["AI_CHAT_VAULT_DIR"] = str(place / "vault")
        environment["AI_CHAT_CONFIG_FILE"] = str(place / "config.toml")

        def run(*command: str) -> str:
            result = subprocess.run(
                command, cwd=place, env=environment, check=True, stdout=subprocess.PIPE, text=True
            )
            return result.stdout

        run(python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", str(wheel))
        location = Path(run(python, "-c", "import app; print(app.__file__)").strip()).resolve()
        assert location.is_relative_to(place), f"imported from {location}"
        assert "serve" in run(str(scripts / "ai-chat-backup"), "--help")

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        command = [python, "-c", "from app.cli import main; main()", "serve", "--port", str(port)]
        server = subprocess.Popen(command, cwd=place, env=environment)
        try:
            base = f"http://127.0.0.1:{port}"
            wait_for(f"{base}/api/v1/health", server)
            check_pages(base)
        finally:
            server.terminate()
            server.wait(timeout=20)
    print(f"{wheel.name} works")


if __name__ == "__main__":
    main()
