import hashlib
import uuid
from io import BytesIO

import httpx
from database import async_session
from main import app
from models import File
from PIL import Image
from storage import storage

from worker import FileFlowWorker


async def account(c):
    result = await c.post(
        "auth/register",
        json={"email": f"{uuid.uuid4().hex}@example.org", "password": "test-user-123"},
    )
    return {"Authorization": "Bearer " + result.json()["access_token"]}


async def test_direct_and_retry():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/"
    ) as c:
        a, b = await account(c), await account(c)
        data = BytesIO()
        Image.new("RGB", (180, 120)).save(data, format="PNG")
        content = data.getvalue()
        meta = {"name": "direct.png", "size": len(content)}
        ticket = (await c.post("files/presign", json=meta, headers=a)).json()
        path = "files/complete/" + ticket["upload_id"]
        assert (await c.post(path, json=meta, headers=a)).status_code == 404
        async with httpx.AsyncClient() as uploader:
            assert (await uploader.put(ticket["url"], content=content)).is_success
        assert (await c.post(path, json=meta, headers=b)).status_code == 404
        entry = (await c.post(path, json=meta, headers=a)).json()
        assert entry["checksum"] == hashlib.sha256(content).hexdigest()
        fid = entry["id"]
        assert (await c.get("files/?limit=1&q=direct", headers=a)).json()[0][
            "id"
        ] == fid
        assert (await c.delete(f"files/{fid}", headers=b)).status_code == 404
        spec = {"file_id": fid, "operations": ["resize"]}
        assert (await c.post("jobs/", json=spec, headers=b)).status_code == 404
        assert (
            await c.post("jobs/", json={**spec, "parameters": {"width": 0}}, headers=a)
        ).status_code == 422
        jid = (await c.post("jobs/", json=spec, headers=a)).json()["id"]
        assert (await c.delete(f"files/{fid}", headers=a)).status_code == 409
        async with async_session() as db:
            key = (await db.get(File, fid)).storage_key
        storage.delete_file(key)
        worker = FileFlowWorker()
        import asyncio

        from delivery import dispatch, promote

        for expected in ["RETRY_WAIT", "RETRY_WAIT", "FAILED"]:
            await worker.process_single_job(jid)
            job = (await c.get(f"jobs/{jid}", headers=a)).json()
            assert job["status"] == expected
            if expected == "RETRY_WAIT":
                await dispatch(worker.client, jid)
                await asyncio.sleep(0.25)
                await promote(worker.client)
        assert job["completed_at"] and job["error_message"]
        storage.upload_file(key, BytesIO(content), len(content), "image/png")
        assert (await c.post(f"jobs/{jid}/retry", headers=a)).is_success
        await worker.process_single_job(jid)
        events = (await c.get(f"jobs/{jid}/history", headers=a)).json()
        assert sum(e["status"] == "RETRY_WAIT" for e in events) == 2
        assert events[-1]["status"] == "COMPLETED"
        rid = (await c.get(f"jobs/{jid}/results", headers=a)).json()[0]["id"]
        for path in [
            f"jobs/{jid}",
            f"jobs/{jid}/history",
            f"jobs/{jid}/results",
            f"results/{rid}/download",
        ]:
            assert (await c.get(path, headers=b)).status_code == 404
        assert (await c.delete(f"files/{fid}", headers=a)).status_code == 204
        assert (await c.get(f"files/{fid}", headers=a)).status_code == 404


async def test_corrupt_input_and_origin():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/"
    ) as c:
        headers = await account(c)
        for name, data in [
            ("broken.jpg", b"\xff\xd8\xffinvalid"),
            ("broken.pdf", b"%PDF-invalid"),
        ]:
            assert (
                await c.post(
                    "files/upload", files={"file": (name, data)}, headers=headers
                )
            ).status_code == 400
        assert (
            await c.post(
                "auth/refresh", headers={"Origin": "https://unexpected.example"}
            )
        ).status_code == 403


async def test_execution_deadline():
    from types import SimpleNamespace

    import pytest
    from runner import execute

    source = SimpleNamespace(
        storage_key="fileflow-test/missing", checksum=None, extension=".png"
    )
    job = SimpleNamespace(id=0, operations=["resize"], parameters={})
    with pytest.raises(TimeoutError):
        await execute(job, source, None, 0.001)
