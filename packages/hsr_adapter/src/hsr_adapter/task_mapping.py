"""选择账号各模块本轮生效的引擎。"""

import json

from hsr_adapter.shared.modules import (
    ENGINE_DISPLAY_NAMES as ENGINE_DISPLAY_NAMES,
)
from hsr_adapter.shared.modules import (
    HSR_TASK_MODULES as HSR_TASK_MODULES,
)
from hsr_adapter.shared.modules import (
    HSRTaskModule,
    ScriptType,
)
from hsr_adapter.shared.modules import (
    engine_label as engine_label,
)
from hsr_adapter.shared.modules import (
    engine_list as engine_list,
)
from hsr_adapter.shared.modules import (
    script_supports as script_supports,
)


def resolve_script_assignment(
    module: HSRTaskModule,
    script_config,
    *,
    user_config=None,
    effective_engines: tuple[ScriptType, ...] | None = None,
) -> ScriptType:
    """解析模块的执行引擎：账号覆盖 → 脚本 TaskMapping → 模块默认值。

    解析出的引擎没有配置路径时改用 ``supported_scripts`` 里第一个已配置的引擎。
    没配路径的引擎在界面上本就选不了，这种改用是常态（例如只装了三月七），
    不算异常，调用方不必提示。

    云·星穹铁道只用三月七（SRA 接不上 MAS 托管的浏览器）：平台为云时账号覆盖
    与脚本 TaskMapping 一律忽略。纯函数，不写日志。
    """

    from .tools.account_switch import is_cloud_platform

    if is_cloud_platform(script_config):
        return "M7A"

    assigned = None
    if user_config is not None:
        raw = user_config.Managed.TaskMapping
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                raw = None
        if isinstance(raw, dict):
            assigned = raw.get(module.key)
    if assigned not in module.supported_scripts:
        assigned = getattr(script_config.TaskMapping, module.key)
    if assigned not in module.supported_scripts:
        assigned = module.default_script
    if effective_engines and assigned not in effective_engines:
        assigned = next(
            (
                engine
                for engine in module.supported_scripts
                if engine in effective_engines
            ),
            assigned,
        )
    return "SRA" if assigned == "SRA" else "M7A"
