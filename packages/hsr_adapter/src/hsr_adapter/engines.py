"""从宿主按操作查找可选引擎；一次运行持有的租约阻止中途拆卸。"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from functools import partial

from auto_mas_core import Plugin


class EngineUnavailable(RuntimeError):
    """当前操作依赖的引擎服务缺失。"""


def engine_enabled(engine: str) -> bool:
    return Plugin.services.get(f"hsr.{engine.lower()}.v1.acquire") is not None


def service(engine: str, operation: str):
    name = f"hsr.{engine.lower()}.v1.{operation}"
    method = Plugin.services.get(name)
    if method is None:
        raise EngineUnavailable(
            f"HSR 引擎 {engine} 未启用或版本不兼容，请在插件中心安装并启用 hsr_{engine.lower()}"
        )
    return method


def call(engine, operation, *args, **kwargs):
    return service(engine, operation)(*args, **kwargs)


@contextmanager
def hold_engines(config, engines):
    """同时持有本次实际配置的引擎，遇到缺少的服务时撤回已取得的租约。"""
    from .shared.settings import resolve_script_path

    with ExitStack() as stack:
        for engine in dict.fromkeys(engines):
            if resolve_script_path(config, engine):
                release = service(engine, "acquire")()
                stack.callback(release)
        yield


def native_provider(engine):
    return service(engine, "native_provider")()


make_m7a_control = partial(call, "M7A", "control")
make_m7a_runner = partial(call, "M7A", "runner")
configure_m7a_runner = partial(call, "M7A", "configure_runner")
write_m7a_patch = partial(call, "M7A", "write_patch")
build_platform_m7a_patch = partial(call, "M7A", "platform_patch")
resolve_m7a_config_path = partial(call, "M7A", "config_path")
prepare_m7a_config = partial(call, "M7A", "prepare_config")
load_m7a_native_config = partial(call, "M7A", "load_config")
load_m7a_yaml = partial(call, "M7A", "parse_config")
make_sra_control = partial(call, "SRA", "control")
make_sra_registry = partial(call, "SRA", "process_registry")
disable_sra_windows_notifications = partial(call, "SRA", "silence_native_notifications")
load_sra_native_config = partial(call, "SRA", "load_config")
resolve_sra_profile_selection = partial(call, "SRA", "select_profile")
sra_cloud_game_enabled = partial(call, "SRA", "uses_cloud_game")
cleanup_sra_temp_config = partial(call, "SRA", "clean_temp")
run_sra_single_task = partial(call, "SRA", "run_step")
build_sra_start_game_config = partial(call, "SRA", "login_config")
write_sra_temp_config = partial(call, "SRA", "write_temp")
