from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

from .log_detect import select_failure_summary_lines

HSRPhase = Literal["daily", "weekly"]
HSRScriptRunner = Literal["M7A", "SRA"]
# cloud：云·星穹铁道。不走 SRA StartGame，按「切号」处理——关上一个账号的
# 云浏览器、起本账号的（每个账号一份 profile，登录态就在里面）。
HSRLoginMode = Literal["sra_switch", "sra_remembered", "m7a_fallback", "cloud"]
HSRModuleResultStatus = Literal["completed", "failed", "incomplete", "skipped"]


@dataclass(frozen=True)
class HSRLoginPlan:
    """HSR 用户本轮进入游戏/登录策略。"""

    mode: HSRLoginMode
    sra_exe_path: Path

    @property
    def uses_sra_start_game(self) -> bool:
        """是否需要在队列中插入 SRA StartGame。"""

        return self.mode in ("sra_switch", "sra_remembered")

    @property
    def needs_account_switch(self) -> bool:
        """是否需要按切号流程重启游戏（云平台下是切换云浏览器）。"""

        return self.mode in ("sra_switch", "cloud")


@dataclass
class CompletionWriteback:
    """真实执行成功后需要写回账号 Data 的完成态"""

    user_id: str
    user_name: str
    reason: str
    fields: list[tuple[str, str, object]]


@dataclass
class HSRModuleResult:
    """单账号单模块的最终执行结果，用于调度台日志和通知汇总。"""

    user_id: str
    user_name: str
    module_key: str
    module_name: str
    script: HSRScriptRunner | str
    status: HSRModuleResultStatus
    reason: str = ""


@dataclass
class HSRRunItem:
    """HSR 队列中的一个真实执行项。"""

    user_name: str
    user_id: str
    phase: HSRPhase
    module_key: str
    module_name: str
    script: HSRScriptRunner
    description: str
    run: Callable[[], Awaitable[object]]
    on_success: Callable[[object], None] | None = None
    last_error: str = ""
    attempts: int = 0
    # 非 HSRRetryableTaskError 的异常（配置或代码错误）补跑也不会变好，置 False 后
    # 只记失败、不进补跑队列
    retryable: bool = True


class HSRRetryableTaskError(RuntimeError):
    """外部脚本已启动但业务执行失败，可在本轮末尾补跑。"""

    def __init__(
        self,
        message: str,
        *,
        result: object | None = None,
    ) -> None:
        super().__init__(message)
        self.result = result


class HSRGameExitedError(HSRRetryableTaskError):
    """游戏进程在外部脚本运行中途退出，当前阶段的剩余模块不应继续。

    继承 ``HSRRetryableTaskError`` 以保持既有的本轮末尾补跑语义；
    ``_run_queue_items`` 按类型识别它，不靠错误文案匹配。
    """


class HSRNonRetryableTaskError(RuntimeError):
    """补跑也不会变好的失败：该账号本轮直接判失败，不进 ``RunTimesLimit`` 补跑。

    与 ``HSRRetryableTaskError`` 是兄弟而不是子类：云·星穹铁道的登录超时、
    排队超时、时长耗尽、云浏览器起不来都属于这一类，补跑只会再等一遍。
    """

    def __init__(
        self,
        message: str,
        *,
        result: object | None = None,
    ) -> None:
        super().__init__(message)
        self.result = result


def external_result_failure_summary(result: object) -> str:
    """提取外部脚本结果中的失败摘要，避免整段日志刷屏。"""

    if result is None:
        return "未知错误"
    error = str(getattr(result, "error", "") or "").strip()
    output = str(getattr(result, "output", "") or "").strip()
    returncode = getattr(result, "returncode", None)
    text = error or output
    if not text and returncode not in (None, 0):
        text = f"进程退出码：{returncode}"
    if not text:
        text = "未知错误"
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(select_failure_summary_lines(lines))


@dataclass(frozen=True, slots=True)
class HSRNativeControlSnapshot:
    """托管级的原生来源就绪诊断，不看任何账号配置。

    ``import_ready``：原生配置文件当前存在（字段名沿用旧契约）。
    ``direct_run_ready``：可执行文件与原生配置文件都存在，原生来源此刻就能跑。
    """

    engine: HSRScriptRunner
    import_ready: bool
    import_reason: str
    direct_run_ready: bool
    direct_run_reason: str

    def asdict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class HSRRunResult:
    status: Literal["completed", "failed", "incomplete", "skipped"]
    summary: str = ""
    error: str = ""
    returncode: int = 0

    @property
    def success(self) -> bool:
        return self.status == "completed"

    @classmethod
    def from_native(
        cls,
        result: Any,
        *,
        default_summary: str,
        default_error: str,
    ) -> "HSRRunResult":
        if bool(getattr(result, "success", False)):
            return cls(
                status="completed",
                summary=str(getattr(result, "output", "") or default_summary),
                returncode=int(getattr(result, "returncode", 0) or 0),
            )
        return cls(
            status="failed",
            error=str(getattr(result, "error", "") or default_error),
            returncode=int(getattr(result, "returncode", 0) or 0),
        )
