"""Build a wheel that contains the web interface, so that users do not need Node.js.

    python -m pip install build
    python scripts/build_wheel.py [--skip-npm-ci]

The result is in backend/dist/. Needs Node.js 22.12+.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
BACKEND = ROOT / "backend"
STATIC = BACKEND / "app" / "static"
LICENSE = BACKEND / "LICENSE"
OUTPUT = BACKEND / "dist"


def run(*command: str, cwd: Path) -> None:
    program = shutil.which(command[0])  # finds npm.cmd on Windows
    if program is None:
        sys.exit(f"{command[0]} was not found")
    print("+", *command, flush=True)
    subprocess.run([program, *command[1:]], cwd=cwd, check=True)


def remove_copies() -> None:
    shutil.rmtree(STATIC, ignore_errors=True)
    LICENSE.unlink(missing_ok=True)
    # setuptools would pack what an earlier build left here.
    shutil.rmtree(BACKEND / "build", ignore_errors=True)


def check(wheel: Path) -> None:
    """Fail if the wheel lacks a part that only shows up missing after the installation."""
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
    scripts = [n for n in names if n.startswith("app/static/assets/") and n.endswith(".js")]
    present = {
        "app/static/index.html": "app/static/index.html" in names,
        "app/static/assets/*.js": bool(scripts),
        "app/static/THIRD_PARTY_LICENSES.md": "app/static/THIRD_PARTY_LICENSES.md" in names,
        "LICENSE": any(n.endswith(".dist-info/licenses/LICENSE") for n in names),
        "app/db/migrations/*.sql": any(n.startswith("app/db/migrations/") for n in names),
    }
    if missing := [name for name, found in present.items() if not found]:
        sys.exit(f"{wheel.name} lacks {', '.join(missing)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-npm-ci", action="store_true", help="keep the installed packages")
    options = parser.parse_args()

    if not options.skip_npm_ci:
        run("npm", "ci", cwd=FRONTEND)
    run("npm", "run", "build", cwd=FRONTEND)
    remove_copies()
    for old in OUTPUT.glob("ai_chat_backup_manager-*.whl"):
        old.unlink()
    try:
        shutil.copytree(FRONTEND / "dist", STATIC)
        shutil.copy(ROOT / "LICENSE", LICENSE)
        run(sys.executable, "-m", "build", "--wheel", "--outdir", str(OUTPUT), cwd=BACKEND)
    finally:
        remove_copies()
    [wheel] = OUTPUT.glob("ai_chat_backup_manager-*.whl")
    check(wheel)
    print(f"Built {wheel.relative_to(ROOT).as_posix()} ({wheel.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
