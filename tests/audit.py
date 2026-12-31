"""Pass only the reviewed Pillow finding while the feed lists no patch."""

import json
import subprocess
import sys


def review(packages):
    for package in packages:
        if "skip_reason" in package:
            raise RuntimeError("Unscanned package")
        for issue in package["vulns"]:
            print(
                package["name"], package["version"], issue["id"], issue["fix_versions"]
            )
            if (
                package["name"].lower(),
                package["version"],
                issue["id"],
                issue["fix_versions"],
            ) != ("pillow", "13.0.0", "CVE-2026-137940", []):
                raise RuntimeError("Unreviewed or fixable vulnerability")
            print("::warning::Unpatched Pillow advisory. See docs/SECURITY.md")


if __name__ == "__main__":
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip_audit",
            "--disable-pip",
            "--no-deps",
            "--progress-spinner",
            "off",
            "-f",
            "json",
            "-r",
            sys.argv[1],
        ],
        stdout=subprocess.PIPE,
        check=False,
    )
    packages = json.loads(result.stdout)["dependencies"]
    if not packages or result.returncode != int(any(p.get("vulns") for p in packages)):
        raise RuntimeError("Incomplete audit")
    review(packages)
