"""Serves the built web interface from the same process as the API."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

# The build in a checkout, and the copy that scripts/build_wheel.py puts into the package.
SOURCE_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
PACKAGED_DIST = Path(__file__).resolve().parent / "static"

# Windows takes these from the registry, where other programs sometimes leave wrong values.
# Browsers do not run a script that arrives as text/plain.
_MEDIA_TYPES = {".js": "text/javascript", ".css": "text/css"}

# Archived chats are untrusted content. Even if something slipped through the renderer, the
# page may not run foreign scripts, load remote images, or send data anywhere else.
_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def default_dist() -> Path | None:
    """Where the built interface is. A checkout comes first, so that a rebuild shows up."""
    for dist in (SOURCE_DIST, PACKAGED_DIST):
        if (dist / "index.html").is_file():
            return dist
    return None


def serve_frontend(app: FastAPI, dist: Path) -> None:
    root = dist.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not Found")
        file = (root / path).resolve()
        if path and file.is_relative_to(root) and file.is_file():
            # Files below assets/ carry a hash of their content in the name.
            cache = (
                "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            )
            return FileResponse(
                file,
                headers={**_HEADERS, "Cache-Control": cache},
                media_type=_MEDIA_TYPES.get(file.suffix),
            )
        if path.startswith("assets/"):
            raise HTTPException(404, "Not Found")
        # Any other path belongs to the client-side router.
        return FileResponse(root / "index.html", headers={**_HEADERS, "Cache-Control": "no-cache"})
