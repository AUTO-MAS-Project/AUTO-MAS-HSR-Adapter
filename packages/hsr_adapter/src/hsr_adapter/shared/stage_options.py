from typing import Any


def _stage_category(
    *,
    category_key: str,
    category_label: str,
    options: list[dict[str, Any]],
    cost: int | None,
    max_count: int | None,
) -> dict[str, Any]:
    return {
        "categoryKey": category_key,
        "categoryLabel": category_label,
        "cost": cost,
        "maxCount": max_count,
        "options": options,
    }


def _stage_option(
    *,
    label: str,
    value: str,
    category_key: str,
    category_label: str,
    detail: str = "",
    m7a: dict[str, Any] | None = None,
    sra: dict[str, Any] | None = None,
    cost: int | None = None,
    max_count: int | None = None,
) -> dict[str, Any]:
    option: dict[str, Any] = {
        "label": label,
        "detail": detail,
        "value": value,
        "categoryKey": category_key,
        "categoryLabel": category_label,
        "cost": cost,
        "maxCount": max_count,
    }
    if m7a is not None:
        option["m7a"] = m7a
    if sra is not None:
        option["sra"] = sra
    return option


def _safe_int(value: Any, default: int | None) -> int | None:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
