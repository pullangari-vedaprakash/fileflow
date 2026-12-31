import uuid
from collections.abc import Awaitable, Callable
from io import BytesIO

from models import ProcessingResult
from PIL import Image
from schemas import Parameters
from storage import storage

from processors.base import BaseProcessor


class ImageProcessor(BaseProcessor):
    async def process(
        self,
        file_bytes: bytes,
        operations: list[str],
        job_id: int,
        options: Parameters,
        progress_callback: Callable[[float], Awaitable[None]] | None = None,
    ) -> list[ProcessingResult]:
        results: list[ProcessingResult] = []
        img = Image.open(BytesIO(file_bytes), formats=("JPEG", "PNG", "WEBP"))
        if img.width * img.height > 25_000_000:
            raise ValueError("Image too large")

        # Convert paletted or RGBA to RGB for standard JPEG conversion if needed
        if img.mode in ("RGBA", "P"):
            rgb_img = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "RGBA":
                rgb_img.paste(img, mask=img.split()[3])
            else:
                rgb_img.paste(img.convert("RGBA"))
            img = rgb_img
        elif img.mode != "RGB":
            img = img.convert("RGB")

        total_ops = max(1, len(operations))

        for i, op in enumerate(operations):
            # Report stage progress (e.g. 10%, 40%, 70%)
            if progress_callback:
                stage_progress = round(10.0 + (i / total_ops) * 80.0, 1)
                await progress_callback(stage_progress)

            if op == "resize":
                resized = img.copy()
                resized.thumbnail(
                    (options.width, options.height), Image.Resampling.LANCZOS
                )
                buf = BytesIO()
                resized.save(buf, format="JPEG", quality=85)
                buf.seek(0)
                data = buf.getvalue()

                key = f"results/{job_id}/{self.attempt}/resize_{uuid.uuid4().hex}.jpg"
                storage.upload_file(key, BytesIO(data), len(data), "image/jpeg")

                results.append(
                    ProcessingResult(
                        job_id=job_id,
                        type="resized",
                        storage_key=key,
                        file_name="resized.jpg",
                        result_metadata={
                            "width": resized.width,
                            "height": resized.height,
                            "bytes": len(data),
                        },
                    )
                )

            elif op == "compress":
                # Aggressive JPEG compression for storage efficiency
                buf = BytesIO()
                img.save(buf, format="JPEG", quality=options.quality, optimize=True)
                buf.seek(0)
                data = buf.getvalue()

                key = f"results/{job_id}/{self.attempt}/compress_{uuid.uuid4().hex}.jpg"
                storage.upload_file(key, BytesIO(data), len(data), "image/jpeg")

                results.append(
                    ProcessingResult(
                        job_id=job_id,
                        type="compressed",
                        storage_key=key,
                        file_name="compressed.jpg",
                        result_metadata={
                            "bytes": len(data),
                            "quality": options.quality,
                        },
                    )
                )

            elif op == "thumbnail":
                thumb = img.copy()
                thumb.thumbnail(
                    (options.thumbnail, options.thumbnail), Image.Resampling.LANCZOS
                )
                buf = BytesIO()
                thumb.save(buf, format="JPEG", quality=75)
                buf.seek(0)
                data = buf.getvalue()

                key = f"results/{job_id}/{self.attempt}/thumb_{uuid.uuid4().hex}.jpg"
                storage.upload_file(key, BytesIO(data), len(data), "image/jpeg")

                results.append(
                    ProcessingResult(
                        job_id=job_id,
                        type="thumbnail",
                        storage_key=key,
                        file_name="thumbnail.jpg",
                        result_metadata={
                            "width": thumb.width,
                            "height": thumb.height,
                            "bytes": len(data),
                        },
                    )
                )

        if progress_callback:
            await progress_callback(100.0)

        return results
