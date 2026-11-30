"""Arranque: python -m vedit_backend [--port N]. Escucha solo en 127.0.0.1."""

from __future__ import annotations

import argparse

import uvicorn

from vedit_core.logs import setup_logging

from .app import create_app
from .settings import Settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Servicio local del editor")
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    settings = Settings.from_env(**({"port": args.port} if args.port else {}))
    setup_logging("backend", settings.paths.logs)
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_config=None)


if __name__ == "__main__":
    main()
