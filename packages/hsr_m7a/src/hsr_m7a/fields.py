from __future__ import annotations

from hsr_adapter.shared.fields import (
    FieldCatalog,
    ManagedFieldSpec,
    _on,
    _specs,
)

_M7A_BUILD_TARGET_ON = _on("build_target_enable")
_M7A_TEAM_ON = _on("instance_team_enable")
_M7A_BORROW_ON = _on("borrow_enable")

M7A_MANAGED_FIELDS: dict[str, tuple[ManagedFieldSpec, ...]] = {
    # 不露出：power_plan_keep / power_plan_continue（体力计划不由 MAS 管）、
    # calyx_golden_preference（三月七读点已注释掉）、power_limit（只有循环模式读）、
    # activity_enable（MAS 按本模块三个活动子开关推导）、weekly_relic_cleanup_timestamp
    # （运行状态）。merge_immersifier 两项三月七 v2026.11 已删，留给旧版本。
    "Daily": (
        ManagedFieldSpec("build_target_enable"),
        *(
            ManagedFieldSpec(key, visible_when=_M7A_BUILD_TARGET_ON)
            for key in (
                "build_target_scheme",
                "build_target_ornament_weekly_count",
                "build_target_use_user_instance_when_only_erosion_and_ornament",
            )
        ),
        *_specs("common", "use_reserved_trailblaze_power", "use_fuel"),
        *_specs(
            "team",
            "instance_team_enable",
            ManagedFieldSpec("instance_team_number", "team", visible_when=_M7A_TEAM_ON),
            ManagedFieldSpec(
                "instance_teams",
                "team",
                visible_when=_M7A_TEAM_ON,
                label="指定副本队伍",
                description=(
                    "为特定副本指定出战队伍，按副本名称匹配；"
                    "没有匹配的副本使用上面的队伍编号。"
                ),
                type="json",
            ),
        ),
        *_specs(
            "support",
            "borrow_enable",
            ManagedFieldSpec(
                "borrow_character_enable", "support", visible_when=_M7A_BORROW_ON
            ),
            ManagedFieldSpec(
                "borrow_friends",
                "support",
                visible_when=_M7A_BORROW_ON,
                label="支援好友列表",
                description="从上到下依次查找。",
                type="json",
            ),
            ManagedFieldSpec(
                "borrow_scroll_times", "support", visible_when=_M7A_BORROW_ON
            ),
        ),
        *_specs(
            "activity",
            "activity_gardenofplenty_enable",
            ManagedFieldSpec(
                "activity_gardenofplenty_instance_type",
                "activity",
                visible_when=_on("activity_gardenofplenty_enable"),
            ),
            "activity_realmofthestrange_enable",
            "activity_planarfissure_enable",
        ),
        *_specs(
            "misc",
            "tp_before_instance",
            "relic_bag_cleanup_enable",
            "break_down_level_four_relicset",
            ManagedFieldSpec(
                "weekly_relic_cleanup_day_of_week",
                "misc",
                visible_when=_on("break_down_level_four_relicset"),
                label="每周清理遗器的起始日",
                description="在游戏刷新时间后执行。",
            ),
            ManagedFieldSpec(
                "weekly_relic_smart_discard_enable",
                "misc",
                visible_when=_on("break_down_level_four_relicset"),
                label="每周清理时先智能弃置五星遗器",
                description="已弃置的遗器会一并分解。",
            ),
            "merge_immersifier",
            ManagedFieldSpec(
                "merge_immersifier_limit",
                "misc",
                visible_when=_on("merge_immersifier"),
            ),
        ),
    ),
    # 不露出：daily_tasks（运行状态）、activity_journey_highlights_notification_enable
    # （MAS 关掉了三月七全部通知）、activity_enable（按签到开关推导）、
    # daily_memory_one_team（三月七内部角色代号 + 秘技序号的队伍配置，只能在三月七
    # GUI 的角色选择器里配；MAS 只露出是否走「回忆一」）。
    "ReceiveRewards": _specs(
        "common",
        "reward_dispatch_enable",
        "reward_mail_enable",
        "reward_assist_enable",
        "reward_quest_enable",
        "reward_srpass_enable",
        "reward_redemption_code_enable",
        "reward_achievement_enable",
        "reward_message_enable",
        "activity_dailycheckin_enable",
        "daily_material_enable",
        "daily_himeko_try_enable",
        "daily_memory_one_enable",
    ),
    # 不露出 weekly_divergent_stable_mode：以托管级「低性能兼容模式」为准。
    "DivergentUniverse": _specs(
        "common",
        "weekly_divergent_type",
        "weekly_divergent_level",
        "weekly_divergent_bonus_enable",
        "divergent_auto_save_enable",
    ),
    # currencywars_strategy_restart_on_special_tags 三月七 v2026.11 已删，留给旧版本。
    "CurrencyWars": _specs(
        "common",
        "currencywars_type",
        "currencywars_rank_difficulty",
        ManagedFieldSpec(
            "currencywars_unfinished_match",
            label="遇到未完成的对局",
            description="",
        ),
        "currencywars_bonus_enable",
        "currencywars_fast_mode",
        "currencywars_strategy",
        ManagedFieldSpec(
            "currencywars_investment_priority",
            label="投资环境与投资策略的选择",
            description="默认策略固定按图鉴优先，不受此项影响。",
        ),
        "currencywars_strategy_restart_on_special_tags",
    ),
}


# ---------------------------------------------------------------- SRA
# 三月七 config.yaml 是平铺的，按键名前缀归模块。activity_ 不自动跟进：
# activity_enable 由 MAS 按已知的活动子开关推导，新活动开关单独打开也不会跑。
_M7A_AUTO_PREFIXES: dict[str, tuple[str, ...]] = {
    "Daily": ("instance_team", "borrow_", "build_target_", "relic_", "weekly_relic_"),
    "ReceiveRewards": ("reward_", "daily_"),
    "DivergentUniverse": ("weekly_divergent_", "divergent_"),
    "CurrencyWars": ("currencywars_",),
}
# 在 MAS 下没有意义的键：由 MAS 推导或钉死的开关、运行状态。
_M7A_AUTO_EXCLUDED: frozenset[str] = frozenset(
    {
        "daily_enable",
        "reward_enable",
        "weekly_divergent_enable",
        "weekly_divergent_stable_mode",
        "currencywars_enable",
        "currencywars_remembrance_trailblazer_name",
        # 手动跑差分宇宙用的模式；周常读 weekly_divergent_type
        "divergent_type",
        # 外置 ASU 路径的队伍类型；MAS 跑的 divergent 命令选队时不读它
        "divergent_team_type",
    }
)
_M7A_AUTO_EXCLUDED_SUFFIXES: tuple[str, ...] = ("_timestamp", "_completed_count")


catalog = FieldCatalog(
    M7A_MANAGED_FIELDS,
    _M7A_AUTO_PREFIXES,
    _M7A_AUTO_EXCLUDED,
    _M7A_AUTO_EXCLUDED_SUFFIXES,
)
