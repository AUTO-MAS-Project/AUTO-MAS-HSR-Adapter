"""在目标 AUTO-MAS 源码和 SDK 上运行回归，沿用宿主的临时配置隔离。"""

import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
host = Path(os.environ.get("AUTO_MAS_HOST_REPO", root.parent / "AUTO-MAS")).resolve()
if not (host / "app/task/user_expander.py").is_file():
    raise RuntimeError("请设置 AUTO_MAS_HOST_REPO，指向目标 AUTO-MAS 源码目录")
sys.path[:0] = [
    str(host),
    str(host / "plugins/auto_mas_core/src"),
    *(str(path) for path in sorted((root / "packages").glob("*/src"))),
]

pytest_plugins = ("tests.conftest", "engine_services")
