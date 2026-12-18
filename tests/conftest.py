"""在目标 AUTO-MAS 源码和 SDK 上运行回归，沿用宿主的临时配置隔离。"""

import importlib
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
host = Path(os.environ.get("AUTO_MAS_HOST_REPO", root.parent / "AUTO-MAS")).resolve()
if not (host / "app/task/user_expander.py").is_file():
    raise RuntimeError("请设置 AUTO_MAS_HOST_REPO，指向目标 AUTO-MAS 源码目录")
sys.path.insert(0, str(host))
# 宿主夹具会把自己的 wheel 缓存放在最前；先加载它，再优先导入本次变更的包。
importlib.import_module("tests.conftest")
if os.environ.get("GITHUB_ACTIONS") != "true":
    sys.path[:0] = [str(path) for path in sorted((root / "packages").glob("*/src"))]

pytest_plugins = ("tests.conftest", "engine_services")
