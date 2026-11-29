from __future__ import annotations

from typing import Any

from hsr_adapter.shared.fields import (
    AUTO_FIELD_GROUP,
    HSRManagedField,
    HSRManagedFieldOption,
    HSRManagedModule,
    ManagedFieldSpec,
    _effective_override_keys,
    _field,
)

from .fields import SRA_REWARD_LABELS, SRA_REWARD_NAMED_KEYS, catalog
from .runtime import _managed_options as _sra_user_managed_options
from .runtime import (
    discover_sra_managed_options,
    load_sra_native_config,
    overlay_sra_managed_options,
)

# 露出哪些键由 managed_fields.SRA_MANAGED_FIELDS 决定；这里只管显示文案。表外的
# enabled / tasklist / redeemCodes 等也给了名称，免得字段表调整后退化成裸键。
_SRA_LABELS = {
    "enabled": "启用该任务",
    "tasklist": "自定义副本清单",
    "replenish.enabled": "自动补充开拓力",
    "replenish.times": "补充次数",
    "replenish.way": "补充方式",
    "useAssistant": "使用支援角色",
    "useBuildTarget": "使用培养目标",
    "materialPriority": "培养目标材料优先",
    "activity.enabled": "体力活动检测",
    "activity.gardenOfPlenty.level1": "花藏繁生：拟造花萼（金）",
    "activity.gardenOfPlenty.level2": "花藏繁生：拟造花萼（赤）",
    "activity.planarFissure.level": "位面分裂：饰品提取",
    "activity.realmOfTheStrange.level": "异器盈界：侵蚀隧洞",
    "redeemCodes": "兑换码",
    "pointRewards.enabled": "领取积分奖励",
    "divergentUniverse.enabled": "执行差分宇宙",
    "divergentUniverse.mode": "运行方式",
    "divergentUniverse.runtimes": "运行次数",
    "divergentUniverse.useTechnique": "使用秘技",
    "currencyWars.enabled": "执行货币战争",
    "currencyWars.mode": "博弈类别",
    "currencyWars.difficulty": "难度",
    "currencyWars.pointRewards": "积分奖励已满时跳过",
    "currencyWars.policy": "策略来源",
    "currencyWars.reroll.bossAffixes": "刷开局：首领词条条件",
    "currencyWars.reroll.bossNames": "刷开局：首领名称条件",
    "currencyWars.reroll.investEnvironments": "刷开局：投资环境条件",
    "currencyWars.reroll.investStrategies": "刷开局：投资策略条件",
    "currencyWars.runtimes": "运行次数",
    "currencyWars.strategy": "攻略文件",
    "currencyWars.strategyIndex": "策略序号",
    "currencyWars.username": "开拓者名称",
}
# SRA_REWARD_LABELS / SRA_REWARD_NAMED_KEYS 定义在 managed_fields，这里沿用导出。
_SRA_LABELS.update(zip(SRA_REWARD_NAMED_KEYS, SRA_REWARD_LABELS, strict=True))
_SRA_REROLL_ONLY = "仅「博弈类别」为「刷开局」时生效。"
# 说明只写能从 SRA 源码（tasks/CosmicStrifeTask.py、tasks/currency_wars/RerollStart.py、
# tasks/TrailblazePowerTask.py）里确认的格式；拿不准的一律指回 SRA 内的同名设置。
_SRA_DESCRIPTIONS = {
    "enabled": "该开关由 MAS 在运行时按任务开关自动设置，此处的值不生效。",
    "tasklist": (
        "SRA 原生的自定义副本清单。MAS 运行时会按本模块「刷取副本」里选择的副本"
        "重新生成，此处的值不生效。"
    ),
    "replenish.times": "0 表示不补充。",
    "useBuildTarget": (
        "开启后由 SRA 按游戏内「培养目标」自动决定要刷的副本，"
        "本模块「刷取副本」里选择的副本将被忽略。"
    ),
    "materialPriority": (
        "识别到材料型副本时跳过饰品提取与侵蚀隧洞；没识别到材料型副本时照常刷。"
    ),
    "activity.enabled": (
        "检测到双倍活动时改刷下方指定的活动关卡；开启后即使未选择体力副本也会运行。"
    ),
    "divergentUniverse.mode": "旧版 SRA 不读取此项。",
    "redeemCodes": "多个兑换码用空格分隔。",
    "currencyWars.mode": (
        "标准博弈、超频博弈会打完整局；「刷开局」只按下方四个重开条件反复重开，"
        "直到开局满足条件为止，不会打完整局。"
    ),
    "currencyWars.policy": "由 SRA 维护，格式见 SRA 内的同名设置。",
    "currencyWars.reroll.bossAffixes": (
        _SRA_REROLL_ONLY + "多个词条用空格分隔；词条前加 ! 表示出现该词条就重开，"
        "例如「削韧 !加速」。留空表示不限。"
    ),
    "currencyWars.reroll.bossNames": (
        _SRA_REROLL_ONLY + "按第一、二、三位面的顺序填写首领名称，用分号分隔，"
        "例如「首领A;首领B;首领C」；某个位面留空表示不限。"
    ),
    "currencyWars.reroll.investEnvironments": (
        _SRA_REROLL_ONLY
        + "多个环境用空格分隔；环境前加 ? 表示可选（出现即可，不强制）。留空表示不限。"
    ),
    "currencyWars.reroll.investStrategies": (
        _SRA_REROLL_ONLY + "按阶段顺序填写投资策略，用分号分隔，例如「策略1;策略2」；"
        "某个阶段留空表示不限。"
    ),
    "currencyWars.runtimes": "本次运行货币战争的局数；刷开局模式下为重开次数上限。",
    "currencyWars.strategy": (
        "SRA 使用的货币战争攻略文件名，对应 SRA 目录下 tasks/currency_wars/strategies"
        " 里的同名 json（不带 .json 后缀）；带 .json 时按文件路径读取。"
        "一般在 SRA 中选好即可，不要手填。"
    ),
    "currencyWars.strategyIndex": "由 SRA 维护的策略序号，一般无需修改；格式见 SRA 内的同名设置。",
    "currencyWars.username": (
        "游戏内显示的开拓者名称，SRA 用它在货币战争里识别自己的角色。"
        "留空时使用该账号在 MAS 中的账号名称。"
    ),
}
_SRA_USERNAME_KEY = "currencyWars.username"
# 只给有依据的边界：次数、序号都是非负整数；没有可靠上界的不设上界，免得挡住用户。
_SRA_RANGES: dict[str, tuple[float | None, float | None]] = {
    # 活动关卡序号平时是下拉（0 = 不刷）；SRA 关卡表读不到时退化成数字框，至少别让填负数。
    "activity.gardenOfPlenty.level1": (0, None),
    "activity.gardenOfPlenty.level2": (0, None),
    "activity.planarFissure.level": (0, None),
    "activity.realmOfTheStrange.level": (0, None),
    "replenish.times": (0, None),
    "divergentUniverse.runtimes": (0, None),
    "currencyWars.runtimes": (0, None),
    "currencyWars.strategyIndex": (0, None),
}
# 选项含义按 SRA 源码：TrailblazePowerTask.replenish 里 way 0/1/2 依次为
# 后备开拓力 / 燃料 / 星琼；CosmicStrifeTask 里 mode 0/1/2 依次为标准 / 超频 / 刷开局；
# divergentUniverse.mode 与 currencyWars.difficulty 按 TasksConfig 的字段说明（v2.25.5）。
_SRA_SELECTS = {
    "replenish.way": (
        HSRManagedFieldOption(0, "后备开拓力"),
        HSRManagedFieldOption(1, "燃料"),
        HSRManagedFieldOption(2, "星琼"),
    ),
    "divergentUniverse.mode": (
        HSRManagedFieldOption(0, "刷单层"),
        HSRManagedFieldOption(1, "完整对局"),
    ),
    "currencyWars.mode": (
        HSRManagedFieldOption(0, "标准博弈"),
        HSRManagedFieldOption(1, "超频博弈"),
        HSRManagedFieldOption(2, "刷开局"),
    ),
    "currencyWars.difficulty": (
        HSRManagedFieldOption(0, "最低难度"),
        HSRManagedFieldOption(1, "最高难度"),
        HSRManagedFieldOption(2, "当前难度"),
    ),
}

_SRA_ACTIVITY_STAGE_CATEGORIES = {
    "activity.gardenOfPlenty.level1": "calyx_golden",
    "activity.gardenOfPlenty.level2": "calyx_crimson",
    "activity.planarFissure.level": "ornament_extraction",
    "activity.realmOfTheStrange.level": "caver_of_corrosion",
}
_SRA_ACTIVITY_STAGE_DESCRIPTION = (
    "检测到对应双倍活动时使用的 SRA 原生关卡；选择‘不刷’则跳过这一类活动副本。"
)


def _sra_activity_stage_options(
    script_config: Any,
) -> dict[str, tuple[HSRManagedFieldOption, ...]]:
    """把已安装 SRA 的动态关卡表转成活动配置下拉选项。"""

    try:
        from .stages import get_sra_stage_options

        payload = get_sra_stage_options(script_config)
    except (FileNotFoundError, OSError, RuntimeError, ValueError, TypeError):
        return {}

    categories = payload.get("categories") if isinstance(payload, dict) else None
    category_by_key = {
        str(category.get("categoryKey")): category
        for category in categories or ()
        if isinstance(category, dict)
    }
    result: dict[str, tuple[HSRManagedFieldOption, ...]] = {}
    for field_key, category_key in _SRA_ACTIVITY_STAGE_CATEGORIES.items():
        options = [HSRManagedFieldOption(0, "不刷")]
        category = category_by_key.get(category_key)
        raw_options = category.get("options") if category else ()
        for option in raw_options or ():
            if not isinstance(option, dict):
                continue
            native = option.get("sra")
            if not isinstance(native, dict):
                continue
            try:
                level = int(native.get("level"))
            except (TypeError, ValueError):
                continue
            label = str(option.get("label") or level)
            detail = str(option.get("detail") or "").strip()
            if detail:
                label = f"{label}｜{detail}"
            options.append(HSRManagedFieldOption(level, label))
        result[field_key] = tuple(options)
    return result


def list_sra_managed_modules(
    script_config: Any, user_config: Any | None = None
) -> tuple[HSRManagedModule, ...]:
    source, _payload = load_sra_native_config(script_config)
    activity_stage_options = _sra_activity_stage_options(script_config)
    result: list[HSRManagedModule] = []
    for module_key in ("Daily", "ReceiveRewards", "DivergentUniverse", "CurrencyWars"):
        values, _section = discover_sra_managed_options(module_key, script_config)
        table_specs = catalog.specs(module_key)
        listed = {spec.key for spec in table_specs}
        # 字段表之外、按规则自动跟进的新键接在后面
        specs = table_specs + tuple(
            ManagedFieldSpec(key, AUTO_FIELD_GROUP)
            for key in values
            if key not in listed
        )
        effective, dropped = overlay_sra_managed_options(
            module_key, script_config, user_config
        )
        overrides = _sra_user_managed_options(user_config, module_key)
        overridden_keys = _effective_override_keys(overrides, dropped)
        fields: list[HSRManagedField] = []
        for spec in specs:
            key = spec.key
            if key not in values:
                continue
            native = values[key]
            value = effective.get(key, native)
            if key == _SRA_USERNAME_KEY:
                # 运行时没填覆盖值就用 MAS 账号名，不用原生 profile 里的名字；
                # 表单显示为空，与说明「留空时使用 MAS 账号名」一致。单项恢复后
                # 前端显示 native_value，所以它也按空串给。
                native = ""
                if not overrides.get(key):
                    value = ""
            fields.append(
                _field(
                    spec,
                    native,
                    value,
                    label=(
                        SRA_REWARD_LABELS[int(key.removeprefix("rewards."))]
                        if key.startswith("rewards.")
                        and key.removeprefix("rewards.").isdigit()
                        and int(key.removeprefix("rewards.")) < len(SRA_REWARD_LABELS)
                        # 自动跟进的新键没有手写名称，先显示原始键名
                        else _SRA_LABELS.get(key, key)
                    ),
                    description=(
                        _SRA_ACTIVITY_STAGE_DESCRIPTION
                        if key in _SRA_ACTIVITY_STAGE_CATEGORIES
                        else _SRA_DESCRIPTIONS.get(key, "")
                    ),
                    options=activity_stage_options.get(key, _SRA_SELECTS.get(key, ())),
                    minimum=_SRA_RANGES.get(key, (None, None))[0],
                    maximum=_SRA_RANGES.get(key, (None, None))[1],
                    overridden=key in overridden_keys,
                )
            )
        result.append(
            HSRManagedModule(
                module_key,
                "SRA",
                tuple(fields),
                str(source),
                dropped_overrides=dropped,
            )
        )
    return tuple(result)
