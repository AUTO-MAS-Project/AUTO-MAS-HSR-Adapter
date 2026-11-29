from __future__ import annotations

from pathlib import Path
from typing import Any

from hsr_adapter.shared.results import HSRNativeControlSnapshot, HSRRunResult
from hsr_adapter.shared.settings import HSREngine, _script_path

from .paths import resolve_m7a_config_path
from .runtime import M7ARunner


class M7ADirectControlSession:
    """一次三月七原生来源运行：以真实安装根目录启动，跑三月七 GUI 里的 config.yaml。"""

    def __init__(self, root: Path, log, script_config: Any = None) -> None:
        self._root = root
        self._log = log
        # 原生来源不写账号配置：云平台只靠环境变量钉（优先于 config.yaml）；客户端
        # 平台不钉云开关，按三月七自己的配置跑（见 configure_m7a_runner）。
        self._script_config = script_config
        self._runner: M7ARunner | None = None
        self._closed = False

    async def run(self, timeout_seconds: int) -> HSRRunResult:
        self._log(
            f"三月七将直接使用脚本当前的原生配置运行"
            f"（{resolve_m7a_config_path(self._root)}）；MAS 只负责外部进程生命周期"
        )
        self._runner = M7ARunner(self._root, log_callback=self._log)
        if self._script_config is not None:
            from .platform import configure_m7a_runner

            configure_m7a_runner(self._runner, self._script_config, direct=True)
        result = await self._runner.run_task("main", timeout=timeout_seconds)
        return HSRRunResult.from_native(
            result,
            default_summary="三月七原生配置执行完成",
            default_error="三月七原生配置执行失败",
        )

    async def cancel(self) -> None:
        if self._runner is not None:
            await self._runner.terminate()

    async def close(self) -> None:
        if self._closed:
            return
        await self.cancel()
        self._closed = True


class M7ANativeControlProvider:
    engine: HSREngine = "M7A"

    def _root(self, script_config: Any) -> Path:
        return Path(_script_path(script_config, "M7A"))

    def native_config_path(self, script_config: Any) -> Path:
        """三月七当前数据目录的配置文件，原生来源直接运行它。"""

        return resolve_m7a_config_path(self._root(script_config))

    def inspect(self, script_config: Any) -> HSRNativeControlSnapshot:
        raw_root = _script_path(script_config, "M7A")
        root = self._root(script_config)
        executable = root / "March7th Assistant.exe"
        config_path = self.native_config_path(script_config)
        if not raw_root:
            import_reason = "请先设置三月七路径"
            direct_reason = "请先设置三月七路径"
        else:
            import_reason = ""
            direct_reason = ""
            if not config_path.is_file():
                # 原生来源直接运行这份文件，没有它就跑不了。
                import_reason = f"三月七原生配置不存在：{config_path}"
                direct_reason = (
                    f"三月七原生配置不存在：{config_path}，请先在三月七中保存一次设置"
                )
            if not executable.is_file():
                direct_reason = (
                    f"三月七路径中未找到 March7th Assistant.exe：{executable}"
                )
        return HSRNativeControlSnapshot(
            engine="M7A",
            import_ready=not import_reason,
            import_reason=import_reason,
            direct_run_ready=not direct_reason,
            direct_run_reason=direct_reason,
        )

    async def open_direct_session(
        self, *, script_config: Any, log
    ) -> M7ADirectControlSession:
        root = self._root(script_config)
        executable = root / "March7th Assistant.exe"
        if not executable.is_file():
            raise FileNotFoundError(
                f"三月七路径中未找到 March7th Assistant.exe：{executable}"
            )
        config_path = self.native_config_path(script_config)
        if not config_path.is_file():
            raise FileNotFoundError(
                f"三月七原生配置不存在：{config_path}，请先在三月七中保存一次设置"
            )
        return M7ADirectControlSession(root, log, script_config)
