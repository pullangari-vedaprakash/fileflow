"""Exercise only the local Compose profile, using synthetic inputs."""

import argparse
import io
import subprocess
import time
import uuid

import httpx
import pymupdf
from PIL import Image


def check_replicas(ids):
    # Limit the read-only query to the four jobs created by this invocation.
    assert len(ids) == 4 and all(type(i) is int and i > 0 for i in ids)
    sql = f"""
    WITH batch AS (SELECT * FROM attempts WHERE job_id IN ({",".join(map(str, ids))}))
    SELECT count(*),count(DISTINCT job_id),count(DISTINCT worker_id),
           count(*) FILTER (WHERE outcome='COMPLETED'),
           EXISTS (SELECT FROM batch a JOIN batch b ON a.worker_id<>b.worker_id
                   AND a.started_at<b.finished_at AND b.started_at<a.finished_at)
    FROM batch"""
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            "compose.local.env",
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            "fileflow",
            "-d",
            "fileflow",
            "-At",
            "-c",
            sql,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    summary = result.stdout.strip()
    print("attempts|jobs|workers|completed|overlap", summary, flush=True)
    assert summary == "4|4|2|4|t"


def run(two_workers=False):
    with httpx.Client(
        base_url="http://127.0.0.1:58080/api/", trust_env=False
    ) as client:
        assert client.get("http://127.0.0.1:58080/").json()["service"] == "FileFlow API"
        assert httpx.get("http://localhost:3000/jobs").status_code == 200
        auth = client.post(
            "auth/register",
            json={
                "email": f"{uuid.uuid4().hex}@example.org",
                "password": "local-only-demo",
            },
        )
        assert auth.status_code == 201, auth.status_code
        client.headers["Authorization"] = "Bearer " + auth.json()["access_token"]
        buf = io.BytesIO()
        Image.new("RGB", (640, 480), "blue").save(buf, format="WEBP")
        with pymupdf.open() as doc:
            doc.new_page().insert_text((20, 20), "Compose test")
            pdf = doc.tobytes()
        inputs = []
        for name, content, ops in [
            ("image.webp", buf.getvalue(), ["resize", "compress", "thumbnail"]),
            ("sample.pdf", pdf, ["extract_text", "generate_preview"]),
        ]:
            file = client.post("files/upload", files={"file": (name, content)})
            assert file.status_code == 201, file.status_code
            inputs.append((name, ops, file.json()["id"]))
        submitted = []
        for name, ops, file_id in inputs * (2 if two_workers else 1):
            response = client.post(
                "jobs/",
                headers={"Idempotency-Key": uuid.uuid4().hex},
                json={"file_id": file_id, "operations": ops},
            )
            assert response.status_code == 201, response.status_code
            submitted.append((response.json()["id"], name, ops))
        for jid, name, ops in submitted:
            job = f"jobs/{jid}"
            for _ in range(60):
                status = client.get(job).json()["status"]
                if status in ("COMPLETED", "FAILED"):
                    break
                time.sleep(1)
            assert status == "COMPLETED", status
            results = client.get(job + "/results").json()
            assert len(results) == len(ops)
            for result in results:
                url = result["download_url"]
                if not url.startswith("http://localhost:55008/"):
                    raise ValueError("Unexpected storage origin")
                downloaded = httpx.get(url, trust_env=False)
                assert downloaded.status_code == 200 and downloaded.content
                if result["type"] == "text":
                    assert "Compose test" in downloaded.text
                else:
                    with Image.open(io.BytesIO(downloaded.content)) as output:
                        output.load()
            print(jid, name, len(results), "outputs verified", flush=True)
        if two_workers:
            check_replicas([jid for jid, _, _ in submitted])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--two-workers", action="store_true")
    run(parser.parse_args().two_workers)
