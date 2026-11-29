from __future__ import annotations

import re
import subprocess
from pathlib import Path

from auto_mas_core.host.utils_common_process_runner import run_process_sync
from hsr_adapter.shared.installation import EngineSpec
from hsr_adapter.shared.modules import ENGINE_DISPLAY_NAMES

_VERSION_TOKEN = re.compile(r"\d+(?:\.\d+)+(?:[-.][0-9A-Za-z.]+)?")


SRA = EngineSpec(
    engine="SRA",
    display_name=ENGINE_DISPLAY_NAMES["SRA"],
    mirrorchyan_rid="StarRailAssistant",
    github_repo="Shasnow/StarRailAssistant",
    executable="SRA-cli.exe",
    # 自建站免 CDK，下载前核对发布记录的版本和 sha256。
    sources=("AutoSite", "GitHub", "MirrorChyan"),
    # 只取 Full：它是三个源唯一共有的变体，也是唯一不制造混合版本的选择。
    _asset_patterns=(("zip", "StarRailAssistant_{tag}.zip"),),
)


def _probe_sra_version(executable: Path) -> str | None:
    """跑 ``SRA-cli.exe --version``。

    argparse 的 ``action='version'`` 在 ``parse_known_args()`` 里就触发，早于
    SRA 自己的提权分支，因此不会弹 UAC——实测 0.09 秒返回。仍设超时兜底，
    免得异常构建把任务卡死。
    """

    if not executable.is_file():
        return None
    try:
        completed = run_process_sync(
            [str(executable), "--version"],
            capture_output=True,
            text=True,
            # 实测 0.09 秒返回。给 10 秒是为了容忍首次运行时的杀毒扫描，再长就
            # 没意义了——读不到版本号只会让更新按「未知版本」处理，不是硬失败。
            timeout=10,
            cwd=str(executable.parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    match = _VERSION_TOKEN.search(f"{completed.stdout}\n{completed.stderr}")
    return match.group(0) if match else None


def update_spec():
    return SRA


def read_version(root: Path) -> str | None:
    raw = _probe_sra_version(root / SRA.executable)
    return ("v" + raw.removeprefix("v")) if raw else None
