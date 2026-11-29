from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from hsr_adapter.shared.fields import (
    HSRManagedField,
    HSRManagedFieldOption,
    HSRManagedModule,
    _effective_override_keys,
    _field,
)
from hsr_adapter.shared.settings import _script_path

from .config import _user_managed_options as _m7a_user_managed_options
from .config import load_m7a_native_config, overlay_m7a_managed_options
from .fields import catalog
from .paths import resolve_m7a_config_path

_M7A_LABEL_FALLBACKS = {
    "instance_teams": "指定副本队伍",
    "borrow_friends": "支援好友列表",
}
_M7A_SELECTS = {
    "build_target_scheme": (
        HSRManagedFieldOption("instance", "按副本名称识别"),
        HSRManagedFieldOption("drop", "按副本素材识别"),
    ),
    "weekly_divergent_type": (
        HSRManagedFieldOption("normal", "常规演算"),
        HSRManagedFieldOption("cycle", "周期演算"),
    ),
    "currencywars_type": (
        HSRManagedFieldOption("normal", "标准博弈"),
        HSRManagedFieldOption("overclock", "超频博弈"),
    ),
    "currencywars_rank_difficulty": (
        HSRManagedFieldOption("lowest", "最低职级"),
        HSRManagedFieldOption("current", "当前职级"),
        HSRManagedFieldOption("highest", "最高职级"),
    ),
    # 三月七 v2026.11 之前的策略；之后的取值从样例配置的注释里解析
    "currencywars_strategy": (
        HSRManagedFieldOption("default", "默认策略"),
        HSRManagedFieldOption("aglaea", "阿格莱雅策略"),
        HSRManagedFieldOption("seele", "希儿策略（测试版）"),
    ),
    "currencywars_unfinished_match": (
        HSRManagedFieldOption("restart", "结算后重新开局"),
        HSRManagedFieldOption("resume", "按所选策略继续"),
    ),
    "currencywars_investment_priority": (
        HSRManagedFieldOption("strategy", "按策略选"),
        HSRManagedFieldOption("catalog", "优先图鉴未收录的"),
    ),
    "weekly_relic_cleanup_day_of_week": tuple(
        HSRManagedFieldOption(number, f"周{name}")
        for number, name in enumerate("一二三四五六日", start=1)
    ),
    # 三月七 GUI 的默认队伍是 1–12 的 SpinBox，存成字符串（"6"）
    "instance_team_number": tuple(
        HSRManagedFieldOption(str(number), f"队伍{number}") for number in range(1, 13)
    ),
    # 三月七 GUI 的沉浸器上限下拉：字符串 "1"–"12"
    "merge_immersifier_limit": tuple(
        HSRManagedFieldOption(str(number), str(number)) for number in range(1, 13)
    ),
    "activity_gardenofplenty_instance_type": (
        HSRManagedFieldOption("拟造花萼（金）", "拟造花萼（金）"),
        HSRManagedFieldOption("拟造花萼（赤）", "拟造花萼（赤）"),
    ),
}
_M7A_PAREN = re.compile(r"（([^（）]*)）")
_M7A_PAREN_HEAD = re.compile(r"[^，、。；：:\s\"“”）]+$")
_M7A_IDENT = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_M7A_LOWER_IDENT = re.compile(r"[a-z][a-z0-9_]*")
_M7A_SLASH_OPTIONS = re.compile(
    r"可选值?[:：]\s*([^\s/，。；（）\"]+(?:/[^\s/，。；（）\"]+)+)"
)
_M7A_QUOTED_OPTION = re.compile(
    r"\"([A-Za-z][A-Za-z0-9_]*)\"\s*([^，。；\"（\s][^，。；\"（]*)"
)


def _m7a_comment_options(comment: str) -> dict[str, str]:
    """从样例配置的注释里解析取值枚举：``{取值: 名称}``，按注释里的顺序。

    认四种写法：``normal（标准博弈）``（引号可有可无）、``连击那刻夏（S2，s2_anaxa）``
    （名称在前、取值在括号里）、``"restart" 结算后重新开局``、``可选值：追击/dot/终结技``
    （取值就是名称）。
    """

    options: dict[str, str] = {}
    for match in _M7A_PAREN.finditer(comment):
        before = comment[: match.start()].rstrip().rstrip('"”')
        head_match = _M7A_PAREN_HEAD.search(before)
        if head_match is None:
            continue
        head = head_match.group()
        for prefix in ("可选值", "可选", "或"):
            head = head.removeprefix(prefix)
        parts = [part.strip() for part in match.group(1).split("，") if part.strip()]
        if _M7A_IDENT.fullmatch(head):
            options.setdefault(head, parts[0] if parts else head)
            continue
        values = [part for part in parts if _M7A_LOWER_IDENT.fullmatch(part)]
        if not head or not values:
            continue
        rest = [part for part in parts if part != values[-1]]
        options.setdefault(
            values[-1], head + (f"（{'，'.join(rest)}）" if rest else "")
        )
    if len(options) < 2:
        options = {
            value: label.strip() for value, label in _M7A_QUOTED_OPTION.findall(comment)
        }
    if len(options) < 2:
        slashed = _M7A_SLASH_OPTIONS.search(comment)
        if slashed:
            options = {value: value for value in slashed.group(1).split("/")}
    return options


def _m7a_select_options(
    key: str, comment: str, native: Any
) -> tuple[HSRManagedFieldOption, ...]:
    """下拉选项：三月七注释里列的取值优先，新版本增删取值不用等 MAS 跟。

    手写表给名称兜底，也是注释解析不出来时的选项来源；当前值不在解析结果里
    （注释写法岔了，或用户留着已下线的取值）时整组退回手写表。
    """

    hand = _M7A_SELECTS.get(key, ())
    parsed = _m7a_comment_options(comment) if isinstance(native, str) else {}
    if len(parsed) < 2 or native not in parsed:
        return hand
    hand_labels = {option.value: option.label for option in hand}
    return tuple(
        HSRManagedFieldOption(value, hand_labels.get(value, label))
        for value, label in parsed.items()
    )


# 上界来自 config.example.yaml 注释或三月七 GUI 控件写明的取值范围。
_M7A_RANGES: dict[str, tuple[float | None, float | None]] = {
    "build_target_ornament_weekly_count": (0, 7),
    "weekly_divergent_level": (1, 6),
    # 三月七 GUI「滚动查找次数」RangeSettingCard1 [1, 10]
    "borrow_scroll_times": (1, 10),
}


def _load_m7a_comments(path: Path) -> dict[str, str]:
    """读取同行或紧邻前置注释中的 M7A 原生字段说明。"""

    if not path.is_file():
        return {}
    comments: dict[str, str] = {}
    pending: list[str] = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            text = stripped.removeprefix("#").strip()
            if text:
                pending.append(text)
            continue
        match = re.match(r"^([A-Za-z][A-Za-z0-9_]*):.*?(?:#\s*(.+))?$", stripped)
        if match:
            inline = str(match.group(2) or "").strip()
            comments[match.group(1)] = inline or " ".join(pending)
        pending = []
    return comments


# 注释里交代取值的句子与分句：开关、下拉、数字框自己就表达了这些，照搬只是噪音
_M7A_VALUE_SENTENCE = re.compile(r"^(true|false)\b", re.IGNORECASE)
_M7A_VALUE_CLAUSE = re.compile(r"^(可选|取值范围|可以是)")


def _m7a_texts(key: str, comment: str) -> tuple[str, str]:
    """把 config.example.yaml 的注释拆成（标题, 说明）。

    注释惯例是「是否XX。true 开启，false 关闭。」「XX，可选值：…」「XX，取值范围
    1-6，…」：标题取第一句里取值分句之前的部分并去掉「是否」；说明只留标题之外
    的补充，取值说明一律丢掉。没有补充时说明为空，前端就不挂问号。
    """

    sentences = [
        text.strip()
        for text in re.split(r"[。；]", comment)
        if text.strip()
        and not _M7A_VALUE_SENTENCE.match(text.strip())
        and not _M7A_VALUE_CLAUSE.match(text.strip())
    ]
    label, extra = "", []
    if sentences:
        first = sentences[0]
        head, colon, tail = first.partition("：")
        enumerated = bool(colon and _M7A_PAREN.search(tail))
        if enumerated:
            # 「XX：a（甲）、b（乙）」：冒号后面全是取值枚举，已经变成下拉
            first = head
        clauses = [clause.strip() for clause in first.split("，")]
        cut = next(
            (i for i, clause in enumerate(clauses) if _M7A_VALUE_CLAUSE.match(clause)),
            len(clauses),
        )
        label = "，".join(clauses[:cut]).replace("是否", "")
        if cut < len(clauses) and clauses[cut].startswith("可选"):
            # 「XX，可选 a（甲）、b（乙）……」：枚举从这里一直写到句末，连同后面
            # 交代旧取值去向的句子都不留
            enumerated = True
            clauses = clauses[:cut]
        if enumerated:
            sentences = sentences[:1]
        rest = "，".join(
            clause for clause in clauses[cut:] if not _M7A_VALUE_CLAUSE.match(clause)
        )
        extra = [rest, *sentences[1:]] if rest else sentences[1:]
    description = "。".join(extra) + "。" if extra else ""
    return _M7A_LABEL_FALLBACKS.get(key) or label or key, description


def list_m7a_managed_modules(
    script_config: Any, user_config: Any | None = None
) -> tuple[HSRManagedModule, ...]:
    raw_root = _script_path(script_config, "M7A")
    if not raw_root:
        raise FileNotFoundError("请先设置三月七路径")
    root = Path(raw_root)
    source = resolve_m7a_config_path(root)
    if not source.is_file():
        raise FileNotFoundError(f"三月七原生配置不存在：{source}")
    payload = load_m7a_native_config(script_config)
    example_path = root / "assets" / "config" / "config.example.yaml"
    comments = _load_m7a_comments(example_path)
    module_warnings: tuple[str, ...] = ()
    if not comments:
        # 字段名称与说明都取自这份带注释的样例；缺了只能退化成原始键名，
        # 要让用户知道为什么表单看起来像一堆变量名。
        module_warnings = (
            f"未找到三月七的配置说明文件 {example_path}，"
            "配置项只能显示原始键名、没有说明；请检查三月七安装是否完整",
        )
    buckets: dict[str, list[HSRManagedField]] = {
        key: []
        for key in ("Daily", "ReceiveRewards", "DivergentUniverse", "CurrencyWars")
    }
    overlay_by_module = {
        module_key: overlay_m7a_managed_options(payload, user_config, module_key)
        for module_key in buckets
    }
    for module_key, fields in buckets.items():
        effective, dropped = overlay_by_module[module_key]
        overridden_keys = _effective_override_keys(
            _m7a_user_managed_options(user_config, module_key), dropped
        )
        # 给了 payload，字段表之外按规则自动跟进的新键接在后面
        for spec in catalog.specs(module_key, payload):
            key = spec.key
            if key not in payload:
                continue
            value = payload[key]
            label, description = _m7a_texts(key, comments.get(key, ""))
            fields.append(
                _field(
                    spec,
                    value,
                    effective.get(key, value),
                    label=label,
                    description=description,
                    options=_m7a_select_options(key, comments.get(key, ""), value),
                    minimum=_M7A_RANGES.get(key, (None, None))[0],
                    maximum=_M7A_RANGES.get(key, (None, None))[1],
                    overridden=key in overridden_keys,
                )
            )
    return tuple(
        HSRManagedModule(
            key,
            "M7A",
            tuple(fields),
            str(source),
            warnings=module_warnings,
            dropped_overrides=tuple(overlay_by_module[key][1]),
        )
        for key, fields in buckets.items()
    )
