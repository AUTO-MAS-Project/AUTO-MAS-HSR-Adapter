from typing import Any

from hsr_adapter.shared.settings import (
    cloud_login_timeout_minutes,
    cloud_max_queue_minutes,
    cloud_use_paid_time,
    is_cloud_platform,
)

from .config import build_m7a_platform_patch
from .runtime import build_m7a_platform_env


def build_platform_m7a_patch(
    script_config: Any, *, debug_port: int | None = None
) -> dict[str, Any]:
    """本轮三月七 config.yaml 的平台字段；云平台的端口取当前账号的云浏览器。"""

    cloud = is_cloud_platform(script_config)
    return build_m7a_platform_patch(
        cloud=cloud,
        debug_port=debug_port,
        max_queue_minutes=cloud_max_queue_minutes(script_config),
        login_timeout_minutes=cloud_login_timeout_minutes(script_config),
        use_paid_time=cloud_use_paid_time(script_config),
    )


def build_platform_m7a_env(
    script_config: Any, *, direct: bool = False
) -> dict[str, str]:
    """本轮三月七进程的平台环境变量。

    客户端平台 + 原生来源不钉云开关：原生来源尊重三月七自己的配置，「原生来源 + 三月七原生
    云模式」是上游一直支持的用法（check() 会提示改用云·星穹铁道平台）。其余组合
    （客户端托管钉 false、云平台钉 true 及浏览器参数）照常。
    """

    if direct and not is_cloud_platform(script_config):
        return {}
    return build_m7a_platform_env(
        cloud=is_cloud_platform(script_config),
        use_paid_time=cloud_use_paid_time(script_config),
    )


def configure_m7a_runner(
    runner: Any, script_config: Any, *, direct: bool = False
) -> None:
    """按游戏平台配置三月七运行器：环境变量钉扎与终止方式，只在这一处决定。

    云平台按进程树终止（子进程只有 chromedriver 与三月七自建的浏览器）；客户端
    平台只杀主进程（三月七可能拉起了游戏客户端，按树杀会把游戏带走）。
    """

    runner.env_overrides = build_platform_m7a_env(script_config, direct=direct)
    runner.kill_tree = is_cloud_platform(script_config)
