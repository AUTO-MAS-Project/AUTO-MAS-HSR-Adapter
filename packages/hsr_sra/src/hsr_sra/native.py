from __future__ import annotations

from pathlib import Path
from typing import Any

from hsr_adapter.shared.results import HSRNativeControlSnapshot, HSRRunResult
from hsr_adapter.shared.settings import HSREngine, _script_path

from .runtime import (
    SRAProcessRegistry,
    get_sra_app_data_dir,
    resolve_sra_profile,
    run_sra_config,
)


class SRADirectControlSession:
    """一次 SRA 原生来源运行：``config_path`` 指向脚本当前的活 profile。"""

    def __init__(self, executable: Path, config_path: Path, log) -> None:
        self._executable = executable
        self._config_path = config_path
        self._log = log
        self._process_registry = SRAProcessRegistry()
        self._closed = False

    async def run(self, timeout_seconds: int) -> HSRRunResult:
        result = await run_sra_config(
            self._executable,
            self._config_path,
            timeout=timeout_seconds,
            process_registry=self._process_registry,
            log_callback=self._log,
        )
        return HSRRunResult.from_native(
            result,
            default_summary="SRA 原生配置执行完成",
            default_error="SRA 原生配置执行失败",
        )

    async def cancel(self) -> None:
        await self._process_registry.terminate_current_process()

    async def close(self) -> None:
        if self._closed:
            return
        await self.cancel()
        await self._process_registry.clear()
        self._closed = True


class SRANativeControlProvider:
    engine: HSREngine = "SRA"

    def _root(self, script_config: Any) -> Path:
        return Path(_script_path(script_config, "SRA"))

    def native_config_path(self, script_config: Any) -> Path:
        """脚本当前选中的 SRA profile 文件，原生来源直接运行它。"""

        _selected_id, selected_path = resolve_sra_profile(
            script_config,
            config_root=get_sra_app_data_dir() / "configs",
        )
        return selected_path

    def inspect(self, script_config: Any) -> HSRNativeControlSnapshot:
        raw_root = _script_path(script_config, "SRA")
        root = self._root(script_config)
        cli = root / "SRA-cli.exe"
        if not raw_root:
            import_reason = "请先设置 SRA 路径"
            direct_reason = "请先设置 SRA 路径"
        else:
            selected_profile = self.native_config_path(script_config)
            import_reason = ""
            direct_reason = ""
            if not selected_profile.is_file():
                # 原生来源直接运行这份文件，没有它就跑不了。
                import_reason = f"SRA 原生配置不存在：{selected_profile.stem}"
                direct_reason = (
                    f"SRA 原生配置不存在：{selected_profile}，请先在 SRA 中保存一次设置"
                )
            if not cli.is_file():
                direct_reason = f"SRA 路径中未找到 SRA-cli.exe：{cli}"
        return HSRNativeControlSnapshot(
            engine="SRA",
            import_ready=not import_reason,
            import_reason=import_reason,
            direct_run_ready=not direct_reason,
            direct_run_reason=direct_reason,
        )

    async def open_direct_session(
        self, *, script_config: Any, log
    ) -> SRADirectControlSession:
        root = self._root(script_config)
        executable = root / "SRA-cli.exe"
        if not executable.is_file():
            raise FileNotFoundError(f"SRA 路径中未找到 SRA-cli.exe：{executable}")

        # SRA 的 --inline run 本来就接任意 config 路径，直接指向用户在 SRA GUI
        # 里维护的 profile，不复制、不建临时目录。
        profile_path = self.native_config_path(script_config)
        if not profile_path.is_file():
            raise FileNotFoundError(
                f"SRA 原生配置不存在：{profile_path}，请先在 SRA 中保存一次设置"
            )
        log(
            f"SRA 将直接执行脚本当前的原生配置「{profile_path.stem}」"
            f"（{profile_path}）；MAS 只负责外部进程生命周期"
        )
        return SRADirectControlSession(executable, profile_path, log)
