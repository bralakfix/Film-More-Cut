"""Difusión de eventos (progreso de trabajos, cambios de proyecto) a la UI por WebSocket.

`publish` se puede llamar desde cualquier hilo; los envíos ocurren en el bucle de asyncio.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import WebSocket, WebSocketDisconnect

log = logging.getLogger(__name__)


class EventHub:
    def __init__(self) -> None:
        self._clients: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def publish(self, event: dict) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        for q in list(self._clients):
            loop.call_soon_threadsafe(q.put_nowait, event)

    async def serve(self, ws: WebSocket) -> None:
        self._loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        self._clients.add(queue)
        try:
            await ws.send_json({"type": "hello"})
            while True:
                await ws.send_json(await queue.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            self._clients.discard(queue)
