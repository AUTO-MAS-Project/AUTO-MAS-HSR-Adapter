"""按已启用的引擎读取安装/更新契约。"""

from pathlib import Path

from hsr_adapter.shared.installation import EngineSpec
from hsr_adapter.shared.installation import SourceId as SourceId
from hsr_adapter.shared.installation import select_asset_name as select_asset_name

from ...engines import service


def get_spec(engine: str) -> EngineSpec:
    return service(engine, "update_spec")()


def read_installed_version(spec: EngineSpec, root: Path) -> str | None:
    return service(spec.engine, "version")(root)


def find_seven_zip(root: Path) -> Path | None:
    """M7A 安装目录自带的 7z 解包器（实测为 7-Zip 23.01）。

    只在 M7A 自己的目录里找：这是它官方更新器用的同一个二进制，我们不额外
    引入 ``py7zr`` 之类的依赖。找不到就让调用方退回 zip 资产。
    """

    candidate = root / "assets" / "binary" / "7za.exe"
    return candidate if candidate.is_file() else None
