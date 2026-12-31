"""Windows-only encrypted backup. Run from the root with explicit authorization."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

from dotenv import dotenv_values

IMAGE = "postgres:18-alpine"


def protect(data, action):
    assert action in ("Protect", "Unprotect")
    code = """$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Security
$b=New-Object IO.MemoryStream
[Console]::OpenStandardInput().CopyTo($b)
$v=[Security.Cryptography.ProtectedData]::ACTION($b.ToArray(),$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
[Console]::OpenStandardOutput().Write($v,0,$v.Length)""".replace("ACTION", action)
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", code],
        input=data,
        capture_output=True,
        check=True,
    ).stdout


def read_backup(path):
    path = Path(path)
    data = protect(path.read_bytes(), "Unprotect")
    if (
        not data.startswith(b"PGDMP")
        or hashlib.sha256(data).hexdigest()
        != path.with_suffix(".sha256").read_text().strip()
    ):
        raise ValueError("Backup integrity check failed")
    return data


def backup(path):
    db = urlsplit(dotenv_values(".env")["DATABASE_URL"])
    if not db.hostname.endswith(".neon.tech") or not db.password:
        raise ValueError("Expected Neon")
    env = os.environ.copy()
    params = {
        "PGHOST": db.hostname.replace("-pooler.", "."),
        "PGDATABASE": unquote(db.path[1:]),
        "PGUSER": unquote(db.username),
        "PGPASSWORD": unquote(db.password),
        "PGSSLMODE": "verify-full",
        "PGSSLROOTCERT": "system",
        "PGCONNECT_TIMEOUT": "15",
        "PGOPTIONS": "-c default_transaction_read_only=on",
    }
    env.update(params)
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--log-driver=none",
            *["--env=" + k for k in params],
            IMAGE,
            "pg_dump",
            "-Fc",
            "--lock-wait-timeout=5s",
        ],
        env=env,
        capture_output=True,
        timeout=180,
        check=False,
    )
    if result.returncode or not result.stdout.startswith(b"PGDMP"):
        print(
            "Dump failed",
            result.returncode,
            [
                x
                for x in (
                    "certificate",
                    "timeout",
                    "password",
                    "resolve",
                    "permission",
                    "SSL",
                    "unsupported",
                )
                if x.encode() in result.stderr
            ],
        )
        raise SystemExit(1)
    data = result.stdout
    protected = protect(data, "Protect")
    if protect(protected, "Unprotect") != data:
        raise RuntimeError("DPAPI mismatch")
    with path.open("xb") as f:
        f.write(protected)
    with path.with_suffix(".sha256").open("x") as f:
        f.write(hashlib.sha256(data).hexdigest())
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--log-driver=none",
            "-i",
            IMAGE,
            "pg_restore",
            "--list",
        ],
        input=read_backup(path),
        check=True,
        capture_output=True,
    )
    print("Verified archive", len(data), "bytes, DPAPI, SHA256, catalog OK")


if __name__ == "__main__":
    filename = Path(sys.argv[1])
    if filename.parent != Path(".private") or filename.suffix != ".dpapi":
        raise SystemExit("Expected .private/<name>.dpapi")
    backup(filename)
