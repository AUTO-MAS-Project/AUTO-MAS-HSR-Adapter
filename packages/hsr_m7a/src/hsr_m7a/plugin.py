"""为统一 HSR 托管提供 M7A 引擎操作。"""

from auto_mas_core import ExtensionPlugin


class EnginePlugin(ExtensionPlugin):
    requires = ("hsr.adapter.v1.contract",)
    provides_services = {
        "hsr.m7a.v1.acquire": "acquire",
        "hsr.m7a.v1.control": "control",
        "hsr.m7a.v1.runner": "runner",
        "hsr.m7a.v1.configure_runner": "configure_runner",
        "hsr.m7a.v1.write_patch": "write_patch",
        "hsr.m7a.v1.platform_patch": "platform_patch",
        "hsr.m7a.v1.config_path": "config_path",
        "hsr.m7a.v1.prepare_config": "prepare_config",
        "hsr.m7a.v1.load_config": "load_config",
        "hsr.m7a.v1.parse_config": "parse_config",
        "hsr.m7a.v1.describe_fields": "describe_fields",
        "hsr.m7a.v1.stage_options": "stage_options",
        "hsr.m7a.v1.native_provider": "native_provider",
        "hsr.m7a.v1.update_spec": "update_spec",
        "hsr.m7a.v1.version": "version",
    }

    async def on_enable(self):
        from .config import load_m7a_native_config, load_m7a_yaml
        from .control import HSRM7AControl
        from .forms import list_m7a_managed_modules
        from .installation import read_version, update_spec
        from .native import M7ANativeControlProvider
        from .paths import prepare_m7a_config, resolve_m7a_config_path
        from .platform import build_platform_m7a_patch, configure_m7a_runner
        from .runtime import M7ARunner
        from .stages import get_m7a_stage_options

        self._active_runs = 0
        self.control = HSRM7AControl
        self.runner = M7ARunner
        self.configure_runner = configure_m7a_runner
        self.write_patch = HSRM7AControl.write_m7a_patch
        self.platform_patch = build_platform_m7a_patch
        self.config_path = resolve_m7a_config_path
        self.prepare_config = prepare_m7a_config
        self.load_config = load_m7a_native_config
        self.parse_config = load_m7a_yaml
        self.describe_fields = list_m7a_managed_modules
        self.stage_options = get_m7a_stage_options
        self.native_provider = M7ANativeControlProvider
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
        return ["M7A 正在运行、更新或恢复配置"] if self._active_runs else []
