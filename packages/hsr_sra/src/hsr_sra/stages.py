from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from hsr_adapter.shared.settings import resolve_script_path
from hsr_adapter.shared.stage_options import _safe_int, _stage_category, _stage_option

HSR_STAGE_ENGINE_SRA = "SRA"
SRA_TP_TASK_ORDER = (
    "calyx_golden",
    "calyx_crimson",
    "stagnant_shadow",
    "caver_of_corrosion",
    "ornament_extraction",
    "echo_of_war",
)

SRA_TP_TASK_LABELS = {
    "calyx_golden": "拟造花萼（金）",
    "calyx_crimson": "拟造花萼（赤）",
    "stagnant_shadow": "凝滞虚影",
    "caver_of_corrosion": "侵蚀隧洞",
    "ornament_extraction": "饰品提取",
    "echo_of_war": "历战余响",
}

SRA_TP_COSTS = {
    "calyx_golden": 10,
    "calyx_crimson": 10,
    "stagnant_shadow": 30,
    "caver_of_corrosion": 40,
    "ornament_extraction": 40,
    "echo_of_war": 30,
}

HSR_STAGE_CATEGORY_LABELS = SRA_TP_TASK_LABELS


def get_sra_stage_options(script_config: Any) -> dict[str, Any]:
    """从 SRA trailblaze_power.toml 读取副本选项。"""

    toml_path = _sra_trailblaze_power_toml_path(script_config)
    return _build_sra_options_from_toml(toml_path)


def _sra_trailblaze_power_toml_path(script_config: Any) -> Path:
    root = resolve_script_path(script_config, "SRA")
    if not root:
        raise RuntimeError("未配置 SRA 路径，无法读取体力副本配置")
    path = Path(root)
    candidates = [
        path / "tasks" / "config" / "trailblaze_power.toml",
        path.parent / "tasks" / "config" / "trailblaze_power.toml",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    checked = "、".join(str(candidate) for candidate in candidates)
    raise FileNotFoundError(f"未找到 SRA trailblaze_power.toml，已检查: {checked}")


def _build_sra_options_from_toml(toml_path: Path) -> dict[str, Any]:
    with toml_path.open("rb") as f:
        data = tomllib.load(f)

    subtasks = data.get("subtasks")
    if not isinstance(subtasks, dict):
        raise ValueError("trailblaze_power.toml 缺少 [subtasks]")

    categories: list[dict[str, Any]] = []
    for task_id in SRA_TP_TASK_ORDER:
        raw = subtasks.get(task_id)
        if not isinstance(raw, dict):
            continue
        category = _sra_category_from_subtask(task_id, raw)
        if category["options"]:
            categories.append(category)

    if not categories:
        raise ValueError("SRA 动态体力副本配置为空")

    return {
        "engine": HSR_STAGE_ENGINE_SRA,
        "source": str(toml_path),
        "categories": categories,
    }


def _sra_category_from_subtask(task_id: str, raw: dict[str, Any]) -> dict[str, Any]:
    category_label = _stage_category_label(task_id, raw.get("name"))
    cost = _safe_int(raw.get("cost"), SRA_TP_COSTS.get(task_id))
    max_count = _safe_int(raw.get("max_count"), None)

    # SRA 的 levels 是内联表数组 ``{ id, name, result }``，``id`` 是 SRA 自己
    # 的关卡编号（也是 ``resources/img/tp/<id> (<level>).png`` 的图片编号），
    # 与数组位置无关：饰品提取、历战余响把最新关卡排在最前。纯字符串数组是
    # 更早的形态，只能按位置编号。
    levels = raw.get("levels")
    results = raw.get("results")
    if isinstance(levels, list) and levels:
        source_items = levels
        detail_items = results if isinstance(results, list) else []
    elif isinstance(results, list) and results:
        source_items = results
        detail_items = []
    else:
        source_items = []
        detail_items = []

    options: list[dict[str, Any]] = []
    seen_levels: set[int] = set()
    for index, item in enumerate(source_items, start=1):
        if isinstance(item, dict):
            label = str(item.get("name") or "").strip()
            detail = str(item.get("result") or "").strip()
            level = _safe_int(item.get("id"), None)
        else:
            label = str(item).strip()
            detail = ""
            if len(detail_items) == len(source_items):
                detail = str(detail_items[index - 1]).strip()
            level = index
        if not label or level is None or level <= 0 or level in seen_levels:
            continue
        seen_levels.add(level)
        options.append(
            _stage_option(
                label=label,
                value=f"SRA::{task_id}::{level}",
                category_key=task_id,
                category_label=category_label,
                detail=detail,
                sra={"id": task_id, "level": level},
                cost=cost,
                max_count=max_count,
            )
        )

    return _stage_category(
        category_key=task_id,
        category_label=category_label,
        options=options,
        cost=cost,
        max_count=max_count,
    )


def _stage_category_label(category_key: str, fallback: Any = None) -> str:
    fallback_text = str(fallback or "").strip()
    return HSR_STAGE_CATEGORY_LABELS.get(category_key) or fallback_text or category_key
