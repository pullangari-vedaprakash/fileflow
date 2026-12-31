import os
import sys
from io import BytesIO

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from database import init_db
from main import app
from storage import storage


def create_test_image(format="PNG"):
    img = Image.new("RGB", (100, 100), color="blue")
    buf = BytesIO()
    img.save(buf, format=format)
    buf.seek(0)
    return buf.getvalue()


def create_test_pdf():
    import pymupdf

    with pymupdf.open() as doc:
        doc.new_page()
        return doc.tobytes()


@pytest.mark.asyncio
async def test_file_upload_and_validation():
    await init_db()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Register User A
        res_a = await client.post(
            "/api/auth/register",
            json={"email": "fileuser_a@fileflow.io", "password": "password123"},
        )
        if res_a.status_code == 400:
            res_a = await client.post(
                "/api/auth/login",
                json={"email": "fileuser_a@fileflow.io", "password": "password123"},
            )
        token_a = res_a.json()["access_token"]
        headers_a = {"Authorization": f"Bearer {token_a}"}

        # 1. Valid PNG Upload
        png_data = create_test_image("PNG")
        res_png = await client.post(
            "/api/files/upload",
            headers=headers_a,
            files={"file": ("test_image.png", png_data, "image/png")},
        )
        assert res_png.status_code == 201
        png_json = res_png.json()
        assert png_json["original_name"] == "test_image.png"
        assert png_json["mime_type"] == "image/png"
        file_a_id = png_json["id"]

        # Verify binary is in object storage
        from database import async_session
        from models import File
        from sqlalchemy import select

        async with async_session() as session:
            f = (
                await session.execute(select(File).where(File.id == file_a_id))
            ).scalar_one()
            downloaded = storage.download_file(f.storage_key)
            assert len(downloaded) == len(png_data)

        # 2. Valid PDF Upload
        pdf_data = create_test_pdf()
        res_pdf = await client.post(
            "/api/files/upload",
            headers=headers_a,
            files={"file": ("document.pdf", pdf_data, "application/pdf")},
        )
        assert res_pdf.status_code == 201

        # 3. Disallowed extension (e.g. CSV or TXT)
        res_csv = await client.post(
            "/api/files/upload",
            headers=headers_a,
            files={"file": ("data.csv", b"col1,col2\n1,2", "text/csv")},
        )
        assert res_csv.status_code == 400

        # 4. Spoofed extension: fake PNG with text content
        res_spoof = await client.post(
            "/api/files/upload",
            headers=headers_a,
            files={"file": ("fake.png", b"this is not an image", "image/png")},
        )
        assert res_spoof.status_code == 400

        # 5. Path traversal attempt in filename
        res_traversal = await client.post(
            "/api/files/upload",
            headers=headers_a,
            files={"file": ("../../evil.png", png_data, "image/png")},
        )
        assert res_traversal.status_code == 201
        assert res_traversal.json()["original_name"] == "evil.png"

        # 6. User B isolation check: User B cannot get User A's file
        res_b = await client.post(
            "/api/auth/register",
            json={"email": "fileuser_b@fileflow.io", "password": "password123"},
        )
        if res_b.status_code == 400:
            res_b = await client.post(
                "/api/auth/login",
                json={"email": "fileuser_b@fileflow.io", "password": "password123"},
            )
        token_b = res_b.json()["access_token"]
        headers_b = {"Authorization": f"Bearer {token_b}"}

        res_unauthorized = await client.get(
            f"/api/files/{file_a_id}", headers=headers_b
        )
        assert res_unauthorized.status_code == 404
