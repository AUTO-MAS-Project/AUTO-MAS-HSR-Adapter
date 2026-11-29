from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from hsr_adapter.shared.constants import (
    M7A_ATTEMPTS_PER_RUN_MAX,
    M7A_EOW_INSTANCE_NAME_KEY,
    M7A_INSTANCE_TYPE_CALYX_CRIMSON,
    M7A_INSTANCE_TYPE_CALYX_GOLDEN,
    M7A_INSTANCE_TYPE_ORNAMENT,
    M7A_INSTANCE_TYPE_RELIC,
    M7A_INSTANCE_TYPE_STAGNANT_SHADOW,
)
from hsr_adapter.shared.settings import resolve_script_path
from hsr_adapter.shared.stage_options import _stage_category, _stage_option

HSR_STAGE_ENGINE_M7A = "M7A"
M7A_CATEGORY_ORDER = (
    M7A_INSTANCE_TYPE_CALYX_GOLDEN,
    M7A_INSTANCE_TYPE_CALYX_CRIMSON,
    M7A_INSTANCE_TYPE_STAGNANT_SHADOW,
    M7A_INSTANCE_TYPE_RELIC,
    M7A_INSTANCE_TYPE_ORNAMENT,
    M7A_EOW_INSTANCE_NAME_KEY,
)

M7A_COSTS = {
    M7A_INSTANCE_TYPE_CALYX_GOLDEN: 10,
    M7A_INSTANCE_TYPE_CALYX_CRIMSON: 10,
    M7A_INSTANCE_TYPE_STAGNANT_SHADOW: 30,
    M7A_INSTANCE_TYPE_RELIC: 40,
    M7A_INSTANCE_TYPE_ORNAMENT: 40,
    M7A_EOW_INSTANCE_NAME_KEY: 30,
}

HSR_STAGE_CATEGORY_LABELS = {
    M7A_INSTANCE_TYPE_CALYX_GOLDEN: "拟造花萼（金）",
    M7A_INSTANCE_TYPE_CALYX_CRIMSON: "拟造花萼（赤）",
    M7A_INSTANCE_TYPE_STAGNANT_SHADOW: "凝滞虚影",
    M7A_INSTANCE_TYPE_RELIC: "侵蚀隧洞",
    M7A_INSTANCE_TYPE_ORNAMENT: "饰品提取",
    M7A_EOW_INSTANCE_NAME_KEY: "历战余响",
}


def get_m7a_stage_options(script_config: Any) -> dict[str, Any]:
    """从 M7A assets/config 读取副本选项。"""

    assets_dir = _m7a_assets_config_dir(script_config)
    return _build_m7a_options_from_assets(assets_dir)


def _m7a_assets_config_dir(script_config: Any) -> Path:
    root = resolve_script_path(script_config, "M7A")
    if not root:
        raise RuntimeError("未配置三月七路径，无法读取副本配置")
    path = Path(root)
    candidates = [
        path / "assets" / "config",
        path.parent / "assets" / "config",
    ]
    for candidate in candidates:
        if (candidate / "instance_names.json").exists() and (
            candidate / "instance_drops.json"
        ).exists():
            return candidate
    checked = "、".join(str(candidate) for candidate in candidates)
    raise FileNotFoundError(
        f"未找到三月七 assets/config 副本配置文件，已检查: {checked}"
    )


def _build_m7a_options_from_assets(assets_dir: Path) -> dict[str, Any]:
    names_path = assets_dir / "instance_names.json"
    drops_path = assets_dir / "instance_drops.json"
    names_data = json.loads(names_path.read_text(encoding="utf-8"))
    drops_data = json.loads(drops_path.read_text(encoding="utf-8"))
    if not isinstance(names_data, dict):
        raise ValueError("instance_names.json 顶层不是 JSON 对象")
    if not isinstance(drops_data, dict):
        drops_data = {}

    categories: list[dict[str, Any]] = []
    for category_key in M7A_CATEGORY_ORDER:
        raw_items = names_data.get(category_key)
        if raw_items is None:
            continue
        category_label = _stage_category_label(category_key)
        options = _m7a_options_from_raw_items(category_key, raw_items, drops_data)
        if not options:
            continue
        categories.append(
            _stage_category(
                category_key=category_key,
                category_label=category_label,
                options=options,
                cost=M7A_COSTS.get(category_key),
                max_count=M7A_ATTEMPTS_PER_RUN_MAX.get(category_key),
            )
        )

    if not categories:
        raise ValueError("三月七动态副本配置为空")

    return {
        "engine": HSR_STAGE_ENGINE_M7A,
        "source": str(assets_dir),
        "categories": categories,
    }


def _m7a_options_from_raw_items(
    category_key: str,
    raw_items: Any,
    drops_data: dict[str, Any],
) -> list[dict[str, Any]]:
    items: list[tuple[str, Any]] = []
    if isinstance(raw_items, dict):
        items = [(str(name), detail) for name, detail in raw_items.items()]
    elif isinstance(raw_items, list):
        items = [(str(name), "") for name in raw_items]

    seen: set[str] = set()
    options: list[dict[str, Any]] = []
    category_label = _stage_category_label(category_key)
    for name, raw_detail in items:
        if not name or name == "无" or name in seen:
            continue
        seen.add(name)
        detail = _m7a_option_detail(category_key, name, raw_detail, drops_data)
        options.append(
            _stage_option(
                label=name,
                value=f"M7A::{category_key}::{name}",
                category_key=category_key,
                category_label=category_label,
                detail=detail,
                m7a={"instanceType": category_key, "instanceName": name},
                cost=M7A_COSTS.get(category_key),
                max_count=M7A_ATTEMPTS_PER_RUN_MAX.get(category_key),
            )
        )
    return options


def _m7a_option_detail(
    category_key: str,
    name: str,
    raw_detail: Any,
    drops_data: dict[str, Any],
) -> str:
    drops = drops_data.get(category_key, {})
    if isinstance(drops, dict):
        value = drops.get(name)
        if isinstance(value, list):
            return " / ".join(str(item) for item in value if str(item).strip())
        if value:
            return str(value)
    if isinstance(raw_detail, list):
        return " / ".join(str(item) for item in raw_detail if str(item).strip())
    if raw_detail:
        return str(raw_detail)
    return ""


def _stage_category_label(category_key: str, fallback: Any = None) -> str:
    fallback_text = str(fallback or "").strip()
    return HSR_STAGE_CATEGORY_LABELS.get(category_key) or fallback_text or category_key
