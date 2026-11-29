from __future__ import annotations

from typing import Any


def build_sra_profiles(script_config: Any) -> dict[str, Any]:
    """列出 ``%APPDATA%/SRA/configs`` 下可选的 SRA 配置档案。

    ``configured`` 是脚本 ``Info.SRAProfile`` 的原值（空串＝自动），``selected``
    是本次实际生效的档案；两者不一致且 ``fallback`` 为真，说明配置的档案文件
    已不存在。``auto_id`` 供前端把「自动」选项标成「自动（Default）」。
    """

    from .runtime import (
        _script_sra_profile_setting,
        list_sra_profiles,
        resolve_sra_profile_selection,
    )

    selection = resolve_sra_profile_selection(script_config)
    auto = resolve_sra_profile_selection(
        {"Info": {"SRAProfile": ""}}, config_root=selection.root
    )
    profiles = list_sra_profiles(selection.root)
    if not selection.root.is_dir():
        unavailable_reason: str | None = (
            f"未找到 SRA 配置目录 {selection.root}，请先在 SRA 中保存一次设置"
        )
    elif not profiles:
        unavailable_reason = (
            f"SRA 配置目录 {selection.root} 下没有任何配置档案，"
            "请先在 SRA 中保存一次设置"
        )
    else:
        unavailable_reason = None
    return {
        "engine": "SRA",
        "root": str(selection.root),
        "available": unavailable_reason is None,
        "unavailable_reason": unavailable_reason,
        "configured": _script_sra_profile_setting(script_config),
        "auto_id": auto.selected_id,
        "selected": selection.selected_id,
        "fallback": selection.fallback,
        "fallback_reason": selection.fallback_reason,
        "profiles": [
            {
                "id": item.stem,
                "path": str(item),
                "selected": item == selection.path,
            }
            for item in profiles
        ],
    }
