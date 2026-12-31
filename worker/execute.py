"""One bounded child per job. Only internal JSON progress/results go to stdout."""

import asyncio
import hashlib
import json
import os
import sys

os.environ["OPENBLAS_NUM_THREADS"] = "1"
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from processors.image_processor import ImageProcessor
from processors.pdf_processor import PDFProcessor
from schemas import Parameters
from storage import storage


async def run():
    if sys.platform == "linux":
        import resource

        # Native PDF libraries reserve large virtual mappings at import.
        # Bound additional address space before opening any user-controlled data.
        mapped_pages = int(Path("/proc/self/statm").read_text().split()[0])
        ceiling = mapped_pages * os.sysconf("SC_PAGE_SIZE") + 768 * 1024**2
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        if hard != resource.RLIM_INFINITY:
            ceiling = min(ceiling, hard)
        resource.setrlimit(resource.RLIMIT_AS, (ceiling, ceiling))
        from config import get_settings

        cpu = get_settings().processing_timeout
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
    request = json.load(sys.stdin)
    content = storage.download_file(request["key"])
    from config import get_settings

    if len(content) > get_settings().max_file_mb * 1024**2 or (
        request["checksum"]
        and hashlib.sha256(content).hexdigest() != request["checksum"]
    ):
        raise ValueError("Invalid source")
    processor = PDFProcessor() if request["ext"] == ".pdf" else ImageProcessor()

    async def progress(value):
        print(json.dumps({"progress": min(value, 95)}), flush=True)

    options = Parameters(**request["parameters"])
    processor.attempt = request["attempt"]
    ops = request["operations"]
    if (
        isinstance(processor, ImageProcessor)
        and len(ops) > 1
        and len(content) <= 4 * 1024**2
    ):
        from io import BytesIO

        from PIL import Image

        with Image.open(BytesIO(content), formats=("JPEG", "PNG", "WEBP")) as img:
            small = img.width * img.height <= 2_000_000
    else:
        small = False
    if small:
        # Separate decoders for independent small image transforms only.
        slots = asyncio.Semaphore(2)
        completed = 0

        async def transform(op):
            nonlocal completed
            async with slots:
                result = await asyncio.to_thread(
                    asyncio.run,
                    processor.process(content, [op], request["id"], options),
                )
                completed += 1
                await progress(int(90 * completed / len(ops)))
                return result

        await progress(5)
        results = [
            r
            for batch in await asyncio.gather(*(transform(op) for op in ops))
            for r in batch
        ]
    else:
        results = await processor.process(
            content, ops, request["id"], options, progress
        )
    print(
        json.dumps(
            {
                "results": [
                    {
                        field: getattr(row, field)
                        for field in (
                            "job_id",
                            "type",
                            "file_name",
                            "storage_key",
                            "result_metadata",
                        )
                    }
                    for row in results
                ]
            }
        )
    )


if __name__ == "__main__":
    import pymupdf
    from PIL import Image, UnidentifiedImageError

    try:
        asyncio.run(run())
    except (
        ValueError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
        pymupdf.FileDataError,
    ):
        sys.exit(65)
