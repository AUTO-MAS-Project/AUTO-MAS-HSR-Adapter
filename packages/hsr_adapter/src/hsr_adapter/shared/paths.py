import os
from pathlib import Path


def get_sra_app_data_dir() -> Path:
    """定位 SRA 与前端共用的账号配置目录。"""

    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "SRA"
    return Path.home() / ".config" / "SRA"
