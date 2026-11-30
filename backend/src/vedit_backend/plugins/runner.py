"""Proceso hijo de un plugin con código (ver host.py). Se ejecuta con `python -I -S runner.py <carpeta-del-plugin>`: solo
ve la biblioteca estándar y la carpeta del plugin. Lee la petición de stdin y escribe la respuesta (JSON) en stdout.

El plugin define `run(payload: dict, ctx: dict) -> dict` en su módulo de entrada. `ctx` trae `permissions`, `project`
(solo con `fs.read:project`) y `cache_dir` (solo con `fs.write:cache`)."""

import importlib
import json
import socket
import sys


def _block_network() -> None:
    def refuse(*_a, **_k):
        raise PermissionError("Este plugin no declara el permiso «network».")

    socket.socket.connect = refuse  # type: ignore[method-assign]
    socket.socket.connect_ex = refuse  # type: ignore[method-assign]
    socket.create_connection = refuse  # type: ignore[assignment]
    socket.getaddrinfo = refuse  # type: ignore[assignment]


def main() -> None:
    folder = sys.argv[1]
    request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    if "network" not in request["permissions"]:
        _block_network()
    sys.path.insert(0, folder)
    module = importlib.import_module(request["module"])
    ctx = {k: request[k] for k in ("permissions", "project", "cache_dir")}
    result = module.run(request["payload"], ctx)
    sys.stdout.write(json.dumps(result))


if __name__ == "__main__":
    main()
