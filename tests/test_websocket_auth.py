from uuid import uuid4

import pytest
from main import app
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


@pytest.fixture
def client(monkeypatch):
    from routers import jobs

    original = app.state.redis
    # TestClient runs its lifespan on a separate loop from pytest-asyncio.
    monkeypatch.setattr(
        jobs,
        "redis_client",
        jobs.connection(),
    )
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.state.redis = original


def account(client):
    token = client.post(
        "/api/auth/register",
        json={"email": f"{uuid4().hex}@example.org", "password": "tests-only"},
    ).json()["access_token"]
    uid = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
    ).json()["id"]
    return uid, token


@pytest.mark.parametrize("token", ["", "invalid.jwt"])
def test_reject(client, token):
    with client.websocket_connect("/ws/1") as ws:
        ws.send_text(token)
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 4001


def test_mismatch(client):
    uid, token = account(client)
    with client.websocket_connect(f"/ws/{uid + 1}") as ws:
        ws.send_text(token)
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_ready(client):
    uid, token = account(client)
    with client.websocket_connect(f"/ws/{uid}") as ws:
        ws.send_text(token)
        assert ws.receive_json() == {"type": "ready"}


def test_rotation_logout(client):
    _uid, token = account(client)
    old = client.cookies.get("ff_refresh")
    fresh = client.post("/api/auth/refresh").json()["access_token"]
    assert (
        client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/refresh", headers={"Cookie": f"ff_refresh={old}"}
        ).status_code
        == 401
    )
    assert client.post("/api/auth/logout").status_code == 200
    assert (
        client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {fresh}"}
        ).status_code
        == 401
    )


def test_cross_user_events(client):
    import json

    import redis
    from config import get_settings
    from queue_service import CHANNEL

    a, token_a = account(client)
    b, token_b = account(client)
    with (
        client.websocket_connect(f"/ws/{a}") as first,
        client.websocket_connect(f"/ws/{b}") as second,
    ):
        for channel, token in ((first, token_a), (second, token_b)):
            channel.send_text(token)
            assert channel.receive_json()["type"] == "ready"
        with redis.from_url(get_settings().redis_url) as publisher:
            for user_id in (b, a):
                assert (
                    publisher.publish(
                        CHANNEL,
                        json.dumps({"user_id": user_id, "type": "job_update"}),
                    )
                    > 0
                )
            assert first.receive_json()["user_id"] == a
            assert second.receive_json()["user_id"] == b
