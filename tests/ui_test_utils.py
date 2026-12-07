"""Shared Playwright route helper for serving split UI static assets."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
}


async def fulfill_ui_asset(route, root: Path) -> None:
    path = urlsplit(route.request.url).path
    if path.startswith("/static/"):
        rel = path.removeprefix("/static/")
        static_root = (root / "ui" / "static").resolve()
        target = (static_root / rel).resolve()
        target.relative_to(static_root)
        content_type = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
        await route.fulfill(status=200, content_type=content_type, body=target.read_bytes())
        return
    await route.fulfill(
        status=200,
        content_type="text/html; charset=utf-8",
        body=(root / "ui" / "static" / "index.html").read_text(encoding="utf-8"),
    )
