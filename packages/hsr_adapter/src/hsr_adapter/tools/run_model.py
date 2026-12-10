from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from auto_mas_core.host.task_client import ClientProcess
from auto_mas_core.host.utils import ProcessManager

from hsr_adapter.shared.results import (
    CompletionWriteback as CompletionWriteback,
)
from hsr_adapter.shared.results import (
    HSRGameExitedError as HSRGameExitedError,
)
from hsr_adapter.shared.results import (
    HSRLoginMode as HSRLoginMode,
)
from hsr_adapter.shared.results import (
    HSRLoginPlan as HSRLoginPlan,
)
from hsr_adapter.shared.results import (
    HSRModuleResult as HSRModuleResult,
)
from hsr_adapter.shared.results import (
    HSRModuleResultStatus as HSRModuleResultStatus,
)
from hsr_adapter.shared.results import (
    HSRNonRetryableTaskError as HSRNonRetryableTaskError,
)
from hsr_adapter.shared.results import (
    HSRPhase as HSRPhase,
)
from hsr_adapter.shared.results import (
    HSRRetryableTaskError as HSRRetryableTaskError,
)
from hsr_adapter.shared.results import (
    HSRRunItem as HSRRunItem,
)
from hsr_adapter.shared.results import (
    HSRScriptRunner as HSRScriptRunner,
)
from hsr_adapter.shared.results import (
    external_result_failure_summary as external_result_failure_summary,
)

from .cloud_browser import CloudBrowser
from .game_resolution import HSRGameResolutionOverride


@dataclass
class HSRRuntimeState:
    """HSR 单次运行中跨账号共享的外部脚本状态。"""

    log_lines: list[str]
    completion_writebacks: list[CompletionWriteback]
    module_results: list[HSRModuleResult] = field(default_factory=list)
    m7a_runner: Any | None = None
    sra_process_registry: Any | None = None
    game_process_manager: ProcessManager = field(default_factory=ClientProcess)
    device: Any | None = None
    game_launch_checked: bool = False
    game_started_by_mas: bool = False
    game_exe_path: Path | None = None
    # 非空表示本次运行已在 Windows 注册表写入临时 1920×1080 覆盖，
    # final_task 必须在关闭游戏后恢复并清空。
    game_resolution_override: HSRGameResolutionOverride | None = None
    last_external_script: HSRScriptRunner | None = None
    game_session_clean: bool = False
    game_transitioning: bool = False
    # 云平台下当前账号的 MAS 托管浏览器；任一时刻只有一个（三月七只认标记不认
    # 账号），换用户时关旧起新，final_task 全关。
    cloud_browser: CloudBrowser | None = None
    # 本轮确认已登录的时刻（user_id → ISO 时间）。运行期脚本配置锁定，等
    # final_task 解锁后再合并进 Cloud.LastLogin。
    cloud_login_times: dict[str, str] = field(default_factory=dict)
    # 本轮已为「需要手动登录」推过通知的用户，同一账号不重复推。
    cloud_login_notified: set[str] = field(default_factory=set)
    # 本轮出现过「三月七自建浏览器」的账号：登录态可能落在三月七的临时 profile
    # 而不是 MAS 的，本轮不写 LastLogin。
    cloud_login_suppressed: set[str] = field(default_factory=set)
    # 当前这条三月七命令里是否拦下过它自建浏览器；每条命令开跑前清零。
    cloud_self_browser_detected: bool = False
    # 最近一次读到的云游戏剩余时长（user_id → (总, 付费, 免费) 分钟）。
    cloud_remaining: dict[str, tuple[int, int, int]] = field(default_factory=dict)

    def record_module_result(self, result: HSRModuleResult) -> None:
        """记录模块最终态；同一账号同一模块以后写入为准。"""

        self.module_results = [
            item
            for item in self.module_results
            if not (
                item.user_id == result.user_id and item.module_key == result.module_key
            )
        ]
        self.module_results.append(result)
