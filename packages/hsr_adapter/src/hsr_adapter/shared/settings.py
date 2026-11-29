from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from auto_mas_core.host.utils import constants as _utils_constants

from .results import HSRPhase

HSREngine = Literal["SRA", "M7A"]

# 引擎回落顺序与 HSRTaskModule.supported_scripts 保持一致
_HSR_ENGINE_ORDER: tuple[HSREngine, ...] = ("M7A", "SRA")

# 各周期的超时配置键与默认值（分钟），默认值须与 HSRConfig.Run_*TimeLimit 一致。
# 托管队列按模块所属周期取值；原生来源整轮跑原生配置，取两者之和。
PHASE_TIMEOUT_CONFIG: dict[HSRPhase, tuple[str, int]] = {
    "daily": ("DailyTimeLimit", 20),
    "weekly": ("WeeklyTimeLimit", 60),
}


def _config_value(config: Any, group: str, key: str, default: Any = None) -> Any:
    """Read one value from old-dev ConfigEntry or a plain mapping."""

    if config is None:
        return default
    if isinstance(config, dict):
        section = config.get(group)
        if isinstance(section, dict):
            value = section.get(key, default)
            return default if value is None else value
        return default
    try:
        value = getattr(getattr(config, group), key)
    except (AttributeError, KeyError, TypeError):
        value = default
    return default if value is None else value


def _script_path(config: Any, engine: HSREngine) -> str:
    """Resolve an engine root from the old-dev script Info group only."""

    return str(_config_value(config, "Info", f"{engine}Path", "") or "").strip()


def resolve_phase_timeout_minutes(script_config: Any, phase: HSRPhase) -> int:
    """读取某个周期的超时上限（分钟），至少 1 分钟。

    ``script_config`` 为 ``None`` 或字段缺失/非法时回落到默认值，与前端和
    ``RangeValidator(1, 9999)`` 的下界保持一致。
    """

    key, default = PHASE_TIMEOUT_CONFIG[phase]
    raw = _config_value(script_config, "Run", key, default)
    try:
        minutes = int(raw or default)
    except (TypeError, ValueError):
        minutes = default
    return max(1, minutes)


def resolve_script_path(config: Any, engine: HSREngine) -> str:
    """Public path resolver shared by old HSR manager/tools and API adapters."""

    return _script_path(config, engine)


def resolve_configured_engines(config: Any) -> tuple[HSREngine, ...]:
    """Resolve ``effective_engines``: the engines whose root path is configured.

    The capability snapshot, ``HSRManager.check`` and the auto-proxy queue all
    read this one contract, so the engine badge shown by the edit pages stays
    the engine that actually runs.
    """

    return tuple(engine for engine in _HSR_ENGINE_ORDER if _script_path(config, engine))


HSRPlanOwner = Literal["script", "user"]


def resolve_plan_owner(user_config: Any) -> HSRPlanOwner | None:
    """按 ``Info.Base`` 决定该账号的任务计划挂在谁身上。

    - ``shared``（共享来源）→ ``"script"``：本托管下所有共享来源账号共用
      ``HSRConfig`` 上的同名组（TaskSwitch / Stage / TaskOpt /
      Managed.Options / TaskMapping）；
    - ``independent``（独立来源）→ ``"user"``：该账号 ``HSRUserConfig`` 上自己的一份；
    - ``native``（原生来源）→ ``None``：没有 MAS 计划，原样运行原生配置。

    账号密码、剩余天数、完成态（``Data``）与通知恒按账号，不随 owner 变化。
    非法值由 Base 字段声明在加载时纠成 ``shared``，这里对空值（如未
    指定账号的接口调用）同样按 ``shared`` 处理。
    """

    base = _utils_constants.normalize_base_source(
        _config_value(user_config, "Info", "Base", "") or ""
    )
    if base == _utils_constants.BASE_NATIVE:
        return None
    if base == _utils_constants.BASE_INDEPENDENT:
        return "user"
    return "script"


def resolve_plan(user_config: Any, script_config: Any) -> Any | None:
    """返回该账号实际生效的任务计划对象；原生来源返回 ``None``。

    两份计划组名、键名完全相同（``declare_hsr_plan_items``），调用方只需把
    返回值当作「读计划键的对象」传下去：读计划键用它，读 ``Info`` / ``Data`` /
    ``Notify`` / ``Control`` 仍用 ``user_config``——脚本配置上没有这些用户键，
    ``ConfigEntry.get`` 缺项直接抛 ``AttributeError``，两者不能混用。
    """

    owner = resolve_plan_owner(user_config)
    if owner is None:
        return None
    return script_config if owner == "script" else user_config


def resolve_user_control(
    user_config: Any,
    *,
    script_config: Any | None = None,
) -> "HSRUserControlSettings":
    """Resolve per-user managed/direct mode from ``Info.Base``.

    ``Info.Base`` 是唯一的模式轴：``native``（原生来源）→ ``direct``，``shared`` /
    ``independent`` 都是 MAS 托管（区别只在计划 owner，见 :func:`resolve_plan_owner`）。
    原生来源跑哪些引擎由 ``Control.{engine}`` 决定，一个都没勾时回落到已配置脚本
    路径的引擎（否则会「原生来源但什么都不跑」）。

    ``Info.IfQuickConfig``：HSR **明确声明不支持覆写常规配置**——SRA/M7A 的原生
    配置由脚本 GUI 维护，MAS 侧托管字段（每日关卡等）的写入深度耦合托管
    运行器（临时配置覆盖而非直接写原生文件），不存在可独立下发的覆写常规配置
    子集，故开关不产生任何行为差异；前端不渲染该开关（死开关）。
    """

    direct = resolve_plan_owner(user_config) is None
    mode: Literal["managed", "direct"] = "direct" if direct else "managed"
    engines: tuple[HSREngine, ...] = tuple(
        engine
        for engine in ("SRA", "M7A")
        if bool(_config_value(user_config, "Control", engine, False))
    )  # type: ignore[assignment]
    if direct and not engines and script_config is not None:
        # 原生来源但未勾选引擎：回落到「配了脚本路径」的引擎，与托管管理页展示的
        # effective_engines 同源，避免用户选了原生来源却什么都不跑。
        engines = resolve_configured_engines(script_config)

        if is_cloud_platform(script_config):
            # 云·星穹铁道只有三月七能跑；回落时不把 SRA 带进来（显式勾了 SRA
            # 的原生来源由 check() 报错）。
            engines = tuple(engine for engine in engines if engine == "M7A")
    return HSRUserControlSettings(
        mode=mode,
        engines=engines,
        daily_limit_minutes=resolve_phase_timeout_minutes(script_config, "daily"),
        weekly_limit_minutes=resolve_phase_timeout_minutes(script_config, "weekly"),
    )


@dataclass(frozen=True, slots=True)
class HSRUserControlSettings:
    """一个账号的托管/原生来源设置。

    原生来源把整份原生配置交给 ``SRA-cli run`` / ``M7A main`` 一次跑完，日常与
    周常没有边界，所以单个引擎的运行上限取脚本「日常 + 周常」两项超时之和，而
    不是托管队列那样按模块分别计时。此前这里写死 120 分钟，用户改超时设置对
    原生来源完全无效（issue #933）。
    """

    mode: Literal["managed", "direct"]
    engines: tuple[HSREngine, ...]
    daily_limit_minutes: int
    weekly_limit_minutes: int

    @property
    def timeout_minutes(self) -> int:
        return self.daily_limit_minutes + self.weekly_limit_minutes

    @property
    def timeout_seconds(self) -> int:
        return self.timeout_minutes * 60


HSRGamePlatform = Literal["Client", "Cloud"]


def resolve_game_platform(script_config: Any) -> HSRGamePlatform:
    """读取脚本的游戏平台；缺字段或非法值按客户端处理。"""

    try:
        value = script_config.Game.Platform
    except (AttributeError, KeyError, TypeError):
        value = None
    return "Cloud" if value == "Cloud" else "Client"


def is_cloud_platform(script_config: Any) -> bool:
    """脚本是否运行云·星穹铁道。"""

    return resolve_game_platform(script_config) == "Cloud"


def _cloud_int(script_config: Any, key: str, default: int) -> int:
    try:
        return max(1, int(getattr(script_config.Cloud, key) or default))
    except (AttributeError, KeyError, TypeError, ValueError):
        return default


def cloud_use_paid_time(script_config: Any) -> bool:
    """是否允许三月七消耗付费时长走快速排队（花钱的开关，默认关）。"""

    try:
        return bool(script_config.Cloud.UsePaidTime)
    except (AttributeError, KeyError, TypeError):
        return False


def cloud_max_queue_minutes(script_config: Any) -> int:
    """云·星穹铁道最长排队时间（分钟），也是每个模块超时的排队预算。"""

    return _cloud_int(script_config, "MaxQueueMinutes", 60)


def cloud_login_timeout_minutes(script_config: Any) -> int:
    """三月七等用户在浏览器里手动登录的时间（分钟）。"""

    return _cloud_int(script_config, "LoginTimeoutMinutes", 20)
