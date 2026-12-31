import asyncio
import json

import redis.asyncio as redis
from auth import authenticated, settings
from database import async_session
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from limits import rate
from queue_service import CHANNEL

router = APIRouter()
channels = {}


async def authorized(token, user_id):
    async with async_session() as db:
        user = await authenticated(token, db)
        return user and user.id == user_id


@router.websocket("/ws/{user_id}")
async def websocket_endpoint(websocket: WebSocket, user_id: int):
    origin = websocket.headers.get("origin")
    if origin and origin not in settings.cors_origins.split(","):
        await websocket.close()
        return
    try:
        address = websocket.client.host if websocket.client else "unknown"
        await rate(
            websocket.app.state.redis, f"ip:{address}:ws", settings.auth_per_minute
        )
    except HTTPException:
        await websocket.close()
        return
    await websocket.accept()
    queue = asyncio.Queue(maxsize=32)
    disconnect = None
    try:
        token = await asyncio.wait_for(websocket.receive_text(), 5)
        if not await authorized(token, user_id):
            await websocket.close(4001)
            return
        channels.setdefault(user_id, set()).add(queue)
        await websocket.send_json({"type": "ready"})
        disconnect = asyncio.create_task(websocket.receive())
        while True:
            pending = asyncio.create_task(queue.get())
            try:
                done, _ = await asyncio.wait(
                    [disconnect, pending],
                    timeout=30,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if disconnect in done:
                    return
                event = pending.result() if pending in done else {"type": "ping"}
            finally:
                pending.cancel()
            if not await authorized(token, user_id):
                await websocket.close(4001)
                return
            await websocket.send_json(event)
    except (TimeoutError, WebSocketDisconnect, OSError):
        pass
    finally:
        if disconnect:
            disconnect.cancel()
        if user_id in channels:
            channels[user_id].discard(queue)
            if not channels[user_id]:
                del channels[user_id]


async def redis_subscriber():
    while True:
        try:
            async with (
                redis.from_url(settings.redis_url, decode_responses=True) as client,
                client.pubsub() as pubsub,
            ):
                await pubsub.subscribe(CHANNEL)
                async for msg in pubsub.listen():
                    if msg["type"] != "message":
                        continue
                    event = json.loads(msg["data"])
                    for queue in channels.get(event["user_id"], ()):
                        if queue.full():
                            queue.get_nowait()
                        queue.put_nowait(event)
        except (redis.RedisError, ValueError, KeyError, TypeError, OSError):
            await asyncio.sleep(3)
