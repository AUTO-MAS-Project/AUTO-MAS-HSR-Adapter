from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

HSREngine = Literal["M7A", "SRA"]


SourceId = Literal["AutoSite", "GitHub", "MirrorChyan"]


_STATION_CONTENT = (
    "https://data2.auto-mas.top/api/v1/files/"
    "starrailassistant/Release/beta/download/content"
)


@dataclass(frozen=True)
class EngineSpec:
    """一个外部引擎的更新契约。"""

    engine: HSREngine
    display_name: str
    mirrorchyan_rid: str
    github_repo: str
    executable: str
    #: 该引擎允许的下载源，首项即 OptionsValidator 的默认/回退值。
    sources: tuple[SourceId, ...]
    #: GitHub 资产名匹配。M7A 的资产名不带版本号，SRA 的带，故用模板函数。
    _asset_patterns: tuple[tuple[str, str], ...]

    def station_url(self) -> str | None:
        """自建站直链。只有 SRA 上了站。"""

        if "AutoSite" not in self.sources:
            return None
        return _STATION_CONTENT

    def asset_patterns(self, tag: str) -> tuple[tuple[str, str], ...]:
        """返回 ``(kind, 资产名)`` 候选，按优先级排列。

        ``kind`` 供上层判断是否需要 7z 解包；真正的取舍在
        :func:`select_asset_name`，这里只做模板展开。
        """

        return tuple(
            (kind, name.format(tag=tag)) for kind, name in self._asset_patterns
        )


def select_asset_name(
    spec: EngineSpec,
    tag: str,
    *,
    can_extract_7z: bool,
) -> tuple[str, str]:
    """挑选要下载的资产，返回 ``(kind, 资产名)``。

    M7A 优先 ``update.7z``（体积只有全量包的四分之一），但它需要 7z 解包器；
    没有解包器时退回 stdlib 能解的 ``full.zip``。SRA 只有一个候选。
    """

    candidates = spec.asset_patterns(tag)
    for kind, name in candidates:
        if kind == "7z" and not can_extract_7z:
            continue
        return kind, name
    # 全部候选都要 7z 而又没有解包器时，退到最后一个（必为 zip 形态）。
    return candidates[-1]
