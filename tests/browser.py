"""Run from the project root after tests.migrate and the frontend build."""

import asyncio
import io
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import asyncpg
import httpx
import pymupdf
from PIL import Image
from playwright.sync_api import sync_playwright

from tests.sandbox import provision


class Static(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory="frontend/build", **kwargs)

    def do_GET(self):
        if not self.path.startswith("/static/"):
            self.path = "/index.html"
        super().do_GET()

    def log_message(self, *args):
        pass


def start(*args):
    return subprocess.Popen(
        [sys.executable, *args], stdout=subprocess.DEVNULL, stderr=None
    )


def stop(proc):
    if proc and proc.poll() is None:
        import psutil

        children = psutil.Process(proc.pid).children(recursive=True)
        for child in children:
            try:
                child.terminate()
            except psutil.NoSuchProcess:
                pass
        if proc.poll() is None:
            proc.terminate()
        proc.wait(10)
        psutil.wait_procs(children, timeout=5)


def server():
    import socket

    for _ in range(20):
        with socket.socket() as check:
            check.settimeout(0.25)
            if check.connect_ex(("127.0.0.1", 58080)) != 0:
                break
        time.sleep(0.25)
    else:
        raise RuntimeError("Port 58080 already in use")
    proc = start("-m", "uvicorn", "main:app", "--app-dir", "backend", "--port", "58080")
    for _ in range(60):
        if proc.poll() is not None:
            raise RuntimeError("API exited")
        try:
            if (
                httpx.get("http://127.0.0.1:58080/").json().get("service")
                == "FileFlow API"
                and proc.poll() is None
            ):
                return proc
        except httpx.TransportError:
            pass
        time.sleep(0.3)
    stop(proc)
    raise RuntimeError("API startup timeout")


def main():
    provision(4)
    sys.path.insert(0, str(Path("backend").resolve()))
    from storage import storage

    if not storage.client.bucket_exists(storage.bucket):
        storage.client.make_bucket(storage.bucket)
    frontend = ThreadingHTTPServer(("127.0.0.1", 3000), Static)
    threading.Thread(target=frontend.serve_forever, daemon=True).start()
    api = worker = None
    try:
        api = server()
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page()
            page.set_default_timeout(35000)
            events = []
            page.on(
                "websocket",
                lambda ws: ws.on(
                    "framereceived", lambda raw: events.append(json.loads(raw))
                ),
            )
            page.on("pageerror", lambda e: print(type(e).__name__))
            page.route(
                "**/*",
                lambda route: (
                    route.continue_()
                    if route.request.url.startswith(
                        (
                            "http://localhost:3000/",
                            "http://localhost:58080/",
                            "http://127.0.0.1:55009/",
                        )
                    )
                    else route.abort()
                ),
            )
            page.goto("http://localhost:3000/register")
            email = f"{uuid.uuid4().hex}@example.org"

            def credentials():
                page.locator("input[type=email]").fill(email)
                for field in page.locator("input[type=password]").all():
                    field.fill("example-only-123")
                page.locator("button[type=submit]").click()
                page.get_by_text("Live updates", exact=True).wait_for()

            credentials()
            page.get_by_text("Logout", exact=True).click()
            page.wait_for_url("**/login")
            credentials()
            print(
                "registration, logout, login and authenticated websocket passed",
                flush=True,
            )
            img = io.BytesIO()
            Image.new("RGB", (640, 320), "teal").save(img, format="PNG")
            with pymupdf.open() as doc:
                doc.new_page().insert_text((50, 50), "Browser sample")
                pdf = doc.tobytes()

            def submit(name, mime, data, option):
                page.locator('a[href="/upload"]').first.click()
                page.locator("input[type=file]").set_input_files(
                    {"name": name, "mimeType": mime, "buffer": data}
                )
                page.get_by_text(option, exact=True).click()
                if name.endswith(".png"):
                    page.get_by_label("Max width (px)").fill("120")
                page.get_by_text("Start processing", exact=True).click()
                page.wait_for_url("**/jobs/*")

            submit("sample.png", "image/png", img.getvalue(), "JPEG Compress")
            page.get_by_text("Cancel Job", exact=True).click()
            page.get_by_text("CANCELLED", exact=True).first.wait_for()
            print("queued cancellation passed", flush=True)
            submit("missing.png", "image/png", img.getvalue(), "JPEG Compress")

            async def key():
                conn = await asyncpg.connect(
                    os.environ["DATABASE_URL"].replace("+asyncpg", "")
                )
                try:
                    return await conn.fetchval(
                        "SELECT storage_key FROM files WHERE original_name='missing.png'"
                    )
                finally:
                    await conn.close()

            with ThreadPoolExecutor(max_workers=1) as executor:
                missing = executor.submit(asyncio.run, key()).result()
            assert missing
            storage.delete_file(missing)
            began = time.perf_counter()
            worker = start("worker/worker.py")
            retry = page.get_by_text("Retry job", exact=True)
            retry.wait_for(timeout=90000)
            print(
                "missing object to DLQ seconds",
                round(time.perf_counter() - began, 3),
                flush=True,
            )
            storage.upload_file(
                missing, io.BytesIO(img.getvalue()), len(img.getvalue()), "image/png"
            )
            began = time.perf_counter()
            retry.click()
            page.get_by_text("Direct Download", exact=True).nth(2).wait_for()
            print(
                "restored input and browser replay seconds",
                round(time.perf_counter() - began, 3),
                flush=True,
            )
            for args, count in [
                (("example.png", "image/png", img.getvalue(), "JPEG Compress"), 3),
                (("sample.pdf", "application/pdf", pdf, "First-Page Preview"), 2),
            ]:
                submit(*args)
                links = page.get_by_text("Direct Download", exact=True)
                links.nth(count - 1).wait_for()
                page.get_by_text("Execution attempts", exact=True).wait_for()
                jid = int(page.url.split("/")[-1])
                frames = [e for e in events if e.get("job_id") == jid]
                assert any(
                    e["status"] == "PROCESSING" and 0 < e["progress"] < 100
                    for e in frames
                )
                assert any(e["status"] == "COMPLETED" for e in frames)
                for link in links.all():
                    url = link.get_attribute("href")
                    response = httpx.get(url)
                    assert response.status_code == 200
                    if ".txt?" in url:
                        assert "Browser sample" in response.text
                    else:
                        with Image.open(io.BytesIO(response.content)) as output:
                            output.load()
                            if "resize_" in url:
                                assert output.size == (120, 60)
                print(args[0], count, "downloads and live progress passed", flush=True)
            ready = sum(e.get("type") == "ready" for e in events)
            began = time.perf_counter()
            stop(api)
            api = server()
            print(
                "API restart seconds", round(time.perf_counter() - began, 3), flush=True
            )
            for _ in range(150):
                if sum(e.get("type") == "ready" for e in events) > ready:
                    break
                page.wait_for_timeout(200)
            else:
                raise AssertionError("No socket reconnect")
            print(
                "socket reconnect from stop seconds",
                round(time.perf_counter() - began, 3),
                flush=True,
            )
            page.reload()
            page.get_by_text("Direct Download", exact=True).nth(1).wait_for()
            page.get_by_text("Live updates", exact=True).wait_for()
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator('a[href="/files"]').click()
            page.get_by_text("sample.pdf", exact=True).wait_for()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            print("restart, session recovery, mobile library passed")
            ops = browser.new_page()
            ops.goto("http://127.0.0.1:58080/ops")
            assert not ops.locator("article").count()
            ops.get_by_label("Operator token").fill(os.environ["MONITOR_TOKEN"])
            ops.get_by_text("Connect", exact=True).click()
            ops.locator("article").first.wait_for()
            assert ops.locator("article").first.inner_text().strip().endswith("4")
            ops.get_by_text("Disconnect", exact=True).click()
            assert not ops.locator("article").count()
            print("live operational dashboard matched four jobs", flush=True)
            browser.close()
    finally:
        stop(worker)
        stop(api)
        frontend.shutdown()
        frontend.server_close()


if __name__ == "__main__":
    main()
