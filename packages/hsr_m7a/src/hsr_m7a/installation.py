from __future__ import annotations

import re
from pathlib import Path

from hsr_adapter.shared.installation import EngineSpec
from hsr_adapter.shared.modules import ENGINE_DISPLAY_NAMES

_VERSION_TOKEN = re.compile(r"\d+(?:\.\d+)+(?:[-.][0-9A-Za-z.]+)?")


M7A = EngineSpec(
    engine="M7A",
    display_name=ENGINE_DISPLAY_NAMES["M7A"],
    mirrorchyan_rid="March7thAssistant",
    github_repo="moesnow/March7thAssistant",
    executable="March7th Assistant.exe",
    sources=("GitHub", "MirrorChyan"),
    # update.7z 约 170MB、解压 565MB；full.zip 约 750MB 但 stdlib 就能解。
    _asset_patterns=(
        ("7z", "update.7z"),
        ("zip", "March7thAssistant_full.zip"),
    ),
)


def _read_m7a_version(root: Path) -> str | None:
    marker = root / "assets" / "config" / "version.txt"
    try:
        text = marker.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    match = _VERSION_TOKEN.search(text)
    return match.group(0) if match else None


def update_spec():
    return M7A


def read_version(root: Path) -> str | None:
    raw = _read_m7a_version(root)
    return ("v" + raw.removeprefix("v")) if raw else None
