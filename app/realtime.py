"""Registro de conexiones WebSocket y envío de eventos."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable

from fastapi import WebSocket

logger = logging.getLogger("nexo.realtime")


class ConnectionManager:
    """Mantiene las conexiones activas por usuario.

    La aplicación está pensada para ejecutarse con un solo proceso: el
    scheduler y los handlers comparten esta instancia en memoria.
    """

    def __init__(self) -> None:
        self._connections: dict[int, list[WebSocket]] = {}

    def online_ids(self, user_ids: Iterable[int] | None = None) -> set[int]:
        online = {user_id for user_id, sockets in self._connections.items() if sockets}
        if user_ids is not None:
            online &= set(user_ids)
        return online

    def is_online(self, user_id: int) -> bool:
        return bool(self._connections.get(user_id))

    async def register(self, user_id: int, websocket: WebSocket) -> None:
        sockets = self._connections.setdefault(user_id, [])
        first_connection = not sockets
        sockets.append(websocket)
        if first_connection:
            await self.broadcast(
                {"type": "presence", "user_id": user_id, "online": True},
                exclude_user=user_id,
            )

    async def unregister(self, user_id: int, websocket: WebSocket) -> None:
        sockets = self._connections.get(user_id)
        if not sockets:
            return
        if websocket in sockets:
            sockets.remove(websocket)
        if not sockets:
            self._connections.pop(user_id, None)
            await self.broadcast(
                {"type": "presence", "user_id": user_id, "online": False},
                exclude_user=user_id,
            )

    @staticmethod
    async def _send(websocket: WebSocket, payload: dict) -> None:
        try:
            await asyncio.wait_for(websocket.send_json(payload), timeout=5)
        except Exception:
            # La conexión se limpia cuando el bucle de recepción detecta el corte.
            logger.debug("No se pudo enviar un evento WebSocket", exc_info=True)

    async def send_to_user(self, user_id: int, payload: dict) -> None:
        for websocket in list(self._connections.get(user_id, [])):
            await self._send(websocket, payload)

    async def broadcast(
        self,
        payload: dict,
        user_ids: Iterable[int] | None = None,
        exclude_user: int | None = None,
    ) -> None:
        if user_ids is None:
            targets = list(self._connections.keys())
        else:
            targets = list(dict.fromkeys(user_ids))
        sends = []
        for user_id in targets:
            if user_id == exclude_user:
                continue
            for websocket in list(self._connections.get(user_id, [])):
                sends.append(self._send(websocket, payload))
        if sends:
            await asyncio.gather(*sends)

    async def broadcast_to_conversation(
        self, conversation_id: int, member_ids: Iterable[int], payload: dict, exclude_user: int | None = None
    ) -> None:
        await self.broadcast(payload, user_ids=member_ids, exclude_user=exclude_user)
