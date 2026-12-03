"""Install Mon3trBot's bundled plugins into the selected AstrBot instance."""

import os
import shutil
from pathlib import Path


if __name__ == "__main__":
    root = Path(os.environ.get("ASTRBOT_ROOT") or Path.cwd()).resolve()
    plugins = Path(__file__).resolve().parent / "plugins"
    target = root / "data" / "plugins"
    for name in ("akasha_rc_patches", "astrbot_plugin_wx_sticker_cache"):
        shutil.copytree(
            plugins / name,
            target / name,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    print(f"Mon3trBot plugins installed in {target}")
