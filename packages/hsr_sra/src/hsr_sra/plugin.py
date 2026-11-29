"""为统一 HSR 托管提供 SRA 引擎操作。"""

from auto_mas_core import ExtensionPlugin


class EnginePlugin(ExtensionPlugin):
    requires = ("hsr.adapter.v1.contract",)
    provides_services = {
        "hsr.sra.v1.acquire": "acquire",
        "hsr.sra.v1.control": "control",
        "hsr.sra.v1.process_registry": "process_registry",
        "hsr.sra.v1.silence_native_notifications": "silence_native_notifications",
        "hsr.sra.v1.load_config": "load_config",
        "hsr.sra.v1.select_profile": "select_profile",
        "hsr.sra.v1.uses_cloud_game": "uses_cloud_game",
        "hsr.sra.v1.clean_temp": "clean_temp",
        "hsr.sra.v1.run_step": "run_step",
        "hsr.sra.v1.login_config": "login_config",
        "hsr.sra.v1.write_temp": "write_temp",
        "hsr.sra.v1.profiles": "profiles",
        "hsr.sra.v1.describe_fields": "describe_fields",
        "hsr.sra.v1.stage_options": "stage_options",
        "hsr.sra.v1.native_provider": "native_provider",
        "hsr.sra.v1.update_spec": "update_spec",
        "hsr.sra.v1.version": "version",
    }

    async def on_enable(self):
        from .control import HSRSRAControl
        from .forms import list_sra_managed_modules
        from .installation import read_version, update_spec
        from .native import SRANativeControlProvider
        from .profiles import build_sra_profiles
        from .runtime import (
            SRAProcessRegistry,
            build_sra_start_game_config,
            cleanup_sra_temp_config,
            disable_sra_windows_notifications,
            load_sra_native_config,
            resolve_sra_profile_selection,
            run_sra_single_task,
            sra_cloud_game_enabled,
            write_sra_temp_config,
        )
        from .stages import get_sra_stage_options

        self._active_runs = 0
        self.control = HSRSRAControl
        self.process_registry = SRAProcessRegistry
        self.silence_native_notifications = disable_sra_windows_notifications
        self.load_config = load_sra_native_config
        self.select_profile = resolve_sra_profile_selection
        self.uses_cloud_game = sra_cloud_game_enabled
        self.clean_temp = cleanup_sra_temp_config
        self.run_step = run_sra_single_task
        self.login_config = build_sra_start_game_config
        self.write_temp = write_sra_temp_config
        self.profiles = build_sra_profiles
        self.describe_fields = list_sra_managed_modules
        self.stage_options = get_sra_stage_options
        self.native_provider = SRANativeControlProvider
        self.update_spec = update_spec
        self.version = read_version

    def acquire(self):
        self._active_runs += 1
        released = False

        def release():
            nonlocal released
            if not released:
                released = True
                self._active_runs -= 1

        return release

    async def teardown_blockers(self):
        return ["SRA 正在运行、更新或恢复配置"] if self._active_runs else []
