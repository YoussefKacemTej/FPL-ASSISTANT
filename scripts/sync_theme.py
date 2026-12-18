"""Regenerate .streamlit/config.toml from the design tokens in ui/theme.py.

python scripts/sync_theme.py          # write
python scripts/sync_theme.py --check  # exit 1 if out of date (CI)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ui.theme import config_toml  # noqa: E402

TARGET = ROOT / ".streamlit" / "config.toml"

if __name__ == "__main__":
    want = config_toml()
    if "--check" in sys.argv:
        ok = TARGET.exists() and TARGET.read_text(encoding="utf-8") == want
        print("config.toml is up to date" if ok else "config.toml is stale: run python scripts/sync_theme.py")
        sys.exit(0 if ok else 1)
    TARGET.write_text(want, encoding="utf-8")
    print(f"wrote {TARGET.relative_to(ROOT)}")
