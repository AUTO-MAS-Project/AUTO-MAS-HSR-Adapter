from __future__ import annotations

from hsr_adapter.shared.archive_labels import SRA_REWARD_LABELS as SRA_REWARD_LABELS
from hsr_adapter.shared.fields import (
    FieldCatalog,
    ManagedFieldSpec,
    ManagedFieldVisibleWhen,
    _on,
    _specs,
)

"""SRA receiveRewards 奖励开关的顺序词表（索引式 ``rewards.<i>`` 与命名键
``rewards.<name>`` 共用同一顺序，顺序以 SRA TasksConfig 为准）"""
SRA_REWARD_NAMED_KEYS = (
    "rewards.trailblazeProfile",
    "rewards.assignments",
    "rewards.mail",
    "rewards.dailyTraining",
    "rewards.namelessHonor",
    "rewards.giftOfOdyssey",
    "rewards.redeemCode",
)
"""SRA 2.22.0 起的具名奖励键，顺序同 ``ReceiveRewardsConfig.to_dict``"""
SRA_REWARD_LEGACY_KEYS = tuple(
    f"rewards.{index}" for index in range(len(SRA_REWARD_NAMED_KEYS))
)
"""旧 profile 的数组式奖励开关（``receiveRewards.rewards[i]`` 展开成 ``rewards.<i>``）。
与具名键同时存在时 SRA 以具名为准，只露出具名键。"""

_SRA_ACTIVITY_ON = _on("activity.enabled")
_SRA_REPLENISH_ON = _on("replenish.enabled")
_SRA_REROLL_MODE = ManagedFieldVisibleWhen("currencyWars.mode", (2,))

SRA_MANAGED_FIELDS: dict[str, tuple[ManagedFieldSpec, ...]] = {
    "Daily": (
        ManagedFieldSpec("useBuildTarget"),
        ManagedFieldSpec("materialPriority", visible_when=_on("useBuildTarget")),
        ManagedFieldSpec("useAssistant"),
        ManagedFieldSpec("replenish.enabled", "replenish"),
        *(
            ManagedFieldSpec(key, "replenish", visible_when=_SRA_REPLENISH_ON)
            for key in ("replenish.way", "replenish.times")
        ),
        ManagedFieldSpec("activity.enabled", "activity"),
        *(
            ManagedFieldSpec(key, "activity", visible_when=_SRA_ACTIVITY_ON)
            for key in (
                "activity.gardenOfPlenty.level1",
                "activity.gardenOfPlenty.level2",
                "activity.planarFissure.level",
                "activity.realmOfTheStrange.level",
            )
        ),
    ),
    # redeemCodes 不露出：兑换码在 SRA 里维护，开关生效时运行期原样拷进临时配置。
    "ReceiveRewards": _specs("common", *SRA_REWARD_NAMED_KEYS, *SRA_REWARD_LEGACY_KEYS),
    # divergentUniverse.mode：SRA 2.21 一度不读它，v2.25.5 的 CosmicStrifeTask
    # 又把它传给差分宇宙（0 刷单层 / 1 完整对局）。
    "DivergentUniverse": _specs(
        "common",
        "divergentUniverse.mode",
        "divergentUniverse.runtimes",
        "divergentUniverse.useTechnique",
        "pointRewards.enabled",
    ),
    # 不露出 currencyWars.strategyIndex / currencyWars.policy：SRA 不读。
    "CurrencyWars": (
        *_specs(
            "common",
            "currencyWars.mode",
            "currencyWars.difficulty",
            "currencyWars.runtimes",
            "currencyWars.pointRewards",
            "currencyWars.strategy",
            "currencyWars.username",
        ),
        *(
            ManagedFieldSpec(key, "reroll", visible_when=_SRA_REROLL_MODE)
            for key in (
                "currencyWars.reroll.bossNames",
                "currencyWars.reroll.bossAffixes",
                "currencyWars.reroll.investEnvironments",
                "currencyWars.reroll.investStrategies",
            )
        ),
    ),
}

# SRA 的 profile 按任务分节：体力、领取奖励各占一节，整节都归本模块；
# 旷宇纷争一节里按点号前缀分给差分宇宙和货币战争。
_SRA_AUTO_PREFIXES: dict[str, tuple[str, ...]] = {
    "Daily": ("",),
    "ReceiveRewards": ("",),
    "DivergentUniverse": ("divergentUniverse.",),
    "CurrencyWars": ("currencyWars.",),
}
_SRA_AUTO_EXCLUDED: frozenset[str] = frozenset(
    {
        "enabled",
        "tasklist",
        "redeemCodes",
        "rewards",
        "divergentUniverse.enabled",
        "currencyWars.enabled",
        # SRA 不读
        "currencyWars.strategyIndex",
        "currencyWars.policy",
    }
)


def select_sra_reward_keys(keys: set[str] | frozenset[str]) -> frozenset[str]:
    """具名奖励键与数组下标键同时存在时丢掉下标键（SRA 以具名为准）。"""

    if any(key in keys for key in SRA_REWARD_NAMED_KEYS):
        return frozenset(key for key in keys if key not in SRA_REWARD_LEGACY_KEYS)
    return frozenset(keys)


catalog = FieldCatalog(SRA_MANAGED_FIELDS, _SRA_AUTO_PREFIXES, _SRA_AUTO_EXCLUDED)
