"""Web server runner for idwatch web GUI."""

from __future__ import annotations

import uvicorn

from .api import create_app


def run(base: str, host: str = "127.0.0.1", port: int = 9001,
        ids_file: str | None = None,
        profiles_file: str | None = None) -> None:
    """Start the web GUI server.

    Binds to localhost only. Serves the FastAPI API and static frontend.
    """
    app = create_app(base, ids_file=ids_file, profiles_file=profiles_file)
    uvicorn.run(app, host=host, port=port, log_level="info")
