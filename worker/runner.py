import asyncio
import json
import sys
from pathlib import Path

from models import ProcessingResult


class PermanentFailure(Exception):
    pass


async def execute(job, file, progress, timeout):
    request = {
        "key": file.storage_key,
        "checksum": file.checksum,
        "ext": file.extension,
        "id": job.id,
        "attempt": getattr(job, "attempt_id", None),
        "operations": job.operations,
        "parameters": job.parameters,
    }
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        str(Path(__file__).with_name("execute.py")),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(timeout):
            proc.stdin.write(json.dumps(request).encode())
            await proc.stdin.drain()
            proc.stdin.close()
            outputs = []
            async for line in proc.stdout:
                event = json.loads(line)
                if "progress" in event:
                    await progress(event["progress"])
                else:
                    outputs = event["results"]
            exit_code = await proc.wait()
            if exit_code == 65:
                raise PermanentFailure
            if exit_code != 0 or len(outputs) != len(job.operations):
                raise ValueError("Processing failed")
            return [ProcessingResult(**result) for result in outputs]
    finally:
        if proc.returncode is None:
            if sys.platform == "win32":
                # Virtual environments can launch a second Python process on Windows.
                import psutil

                try:
                    for child in psutil.Process(proc.pid).children(recursive=True):
                        child.kill()
                except psutil.NoSuchProcess:
                    pass
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
