"""Zip the repo for sharing: only files tracked by git (no .venv, caches or data).

python scripts/package.py            -> dist/fpl-assistant-<version>.zip
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_BYTES = 1_000_000


def main() -> int:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.split()
    out = ROOT / "dist" / f"fpl-assistant-{version}.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in files:
            zf.write(ROOT / name, f"fpl-assistant/{name}")
    size = out.stat().st_size
    print(f"wrote {out.relative_to(ROOT)}: {len(files)} files, {size / 1024:.0f} KiB")
    if size > MAX_BYTES:
        print("warning: archive is over 1 MB - is something large tracked?", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
