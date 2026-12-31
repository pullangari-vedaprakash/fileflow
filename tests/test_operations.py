import io
import json
import uuid
from pathlib import Path

import httpx
import pytest
import yaml
from config import Settings, get_settings
from main import app
from PIL import Image
from prometheus_client.parser import text_string_to_metric_families
from telemetry import logger

from tests.test_phase_one import account


@pytest.fixture
async def client():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/"
    ) as c:
        yield c


async def test_monitor_isolation(client, monkeypatch):
    settings = get_settings()
    headers = await account(client)
    token = {"Authorization": "Bearer " + settings.monitor_token}
    for path in ("metrics", "ops/data"):
        assert (await client.get(path)).status_code == 403
        assert (await client.get(path, headers=headers)).status_code == 403
        result = await client.get(path, headers=token)
        assert (
            result.status_code == 200 and result.headers["cache-control"] == "no-store"
        )
        assert settings.monitor_token not in result.text
        if path == "metrics":
            values = {
                s.name
                for f in text_string_to_metric_families(result.text)
                for s in f.samples
            }
            assert {
                "fileflow_active_workers",
                "fileflow_jobs",
                "fileflow_api_duration_seconds_bucket",
                "fileflow_recoveries",
            } <= values
        else:
            assert result.json()["api_requests"] > 0
    monkeypatch.setattr(settings, "monitor_token", "")
    assert (await client.get("metrics", headers=token)).status_code == 403


async def test_redaction(client, monkeypatch):
    events = []
    monkeypatch.setattr(logger, "info", lambda line: events.append(json.loads(line)))
    cid = uuid.uuid4().hex
    result = await client.get(
        "health/live?signature=secret-test",
        headers={"X-Correlation-ID": cid, "Authorization": "secret-test"},
    )
    assert result.headers["x-correlation-id"] == cid
    bad = await client.post(
        "api/auth/login",
        json={"password": "secret-test"},
        headers={"X-Correlation-ID": "secret-test"},
    )
    assert bad.headers["x-request-id"] != result.headers["x-request-id"]
    assert bad.status_code == 422 and events[-1]["error"] == "4xx"
    assert "secret-test" not in json.dumps(events)
    assert (await client.get("health/ready")).status_code == 200


async def test_reject_disguised_tiff(client):
    data = io.BytesIO()
    Image.new("RGB", (12, 12)).save(data, "TIFF")
    result = await client.post(
        "api/files/upload",
        headers=await account(client),
        files={"file": ("image.png", data.getvalue(), "image/png")},
    )
    assert result.status_code in (400, 415, 422)
    for path in [
        "backend/routers/files.py",
        "worker/execute.py",
        "worker/processors/image_processor.py",
    ]:
        source = Path(path).read_text()
        assert "ImageMath" not in source and 'formats=("JPEG", "PNG", "WEBP")' in source


def test_audit_policy():
    from tests.audit import review

    finding = {
        "name": "pillow",
        "version": "13.0.0",
        "vulns": [{"id": "CVE-2026-137940", "fix_versions": []}],
    }
    review([finding])
    finding["vulns"][0]["fix_versions"] = ["future"]
    with pytest.raises(RuntimeError):
        review([finding])
    with pytest.raises(RuntimeError):
        review([{"skip_reason": "unavailable"}])


def test_configuration(monkeypatch):
    monkeypatch.setenv("DEBUG", "false")
    with pytest.raises(ValueError):
        Settings()
    with pytest.raises(ValueError):
        Settings(debug=True, monitor_token="short")
    blueprint = yaml.safe_load(Path("render.yaml").read_text())
    (service,) = blueprint["services"]
    assert service["healthCheckPath"] == "/health/ready" and service["plan"] == "free"
    env = {v["key"]: v.get("value") for v in service["envVars"]}
    assert {
        "DATABASE_URL",
        "REDIS_URL",
        "JWT_SECRET",
        "CORS_ORIGINS",
        "MINIO_ACCESS_KEY",
        "MINIO_SECRET_KEY",
        "MINIO_ENDPOINT",
        "MINIO_BUCKET",
    } <= env.keys()
    assert env["DEBUG"] == "false" and env["COOKIE_SAMESITE"] == "none"
    settings = Settings(
        database_url="postgresql://db.invalid/fileflow?sslmode=require",
        redis_url="rediss://cache.invalid",
        minio_secure=True,
        cors_origins="https://web.invalid",
    )
    assert not settings.debug
    assert (
        json.loads(Path("frontend/vercel.json").read_text())["outputDirectory"]
        == "build"
    )
