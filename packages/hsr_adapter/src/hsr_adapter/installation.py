"""托管设置页可安装并启用用户选择的引擎。"""

from auto_mas_core import Config, Plugin, PluginState

ENGINE_PACKAGES = {
    "M7A": ("hsr_m7a", "auto-mas-hsr-m7a"),
    "SRA": ("hsr_sra", "auto-mas-hsr-sra"),
}


async def enable_engine(engine: str) -> str | None:
    try:
        name, package = ENGINE_PACKAGES[engine]
    except KeyError as error:
        raise ValueError(f"不支持的 HSR 引擎：{engine}") from error
    record = Config.plugin_registry.by_name(name)
    if record is None or record.info.code_drift == "package_removed":
        from auto_mas_core.plugin import PluginMeta

        result = await Plugin.install(
            PluginMeta.build(info={"plugin_name": name, "package_name": package})
        )
        if result.get("restart_required"):
            return "引擎插件已准备好，重启 AUTO-MAS 后生效"
        record = Config.plugin_registry.by_name(name)
    if record is None:
        raise RuntimeError(f"安装后未找到引擎插件：{name}")
    if record._plugin_cls is None:
        await Plugin.load(record)
    if record.info.state != PluginState.ENABLED:
        await Plugin.enable(record)
    if record.info.state != PluginState.ENABLED:
        raise RuntimeError(f"未能启用引擎插件：{name}")
    return None
