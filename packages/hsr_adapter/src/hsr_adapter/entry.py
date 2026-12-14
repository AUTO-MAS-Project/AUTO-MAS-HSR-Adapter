"""在解析插件类时匹配宿主能力，旧主程序仍由内置 HSR 接管。"""

from importlib import import_module

from auto_mas_core import (
    Config,
    ExtensionPlugin,
    PluginPrecheckError,
    ScriptEntry,
    ScriptTypeDecl,
)


class HostUpgradeRequired(ExtensionPlugin):
    async def pre_enable(self):
        raise PluginPrecheckError(
            "请先升级 AUTO-MAS 主程序至支持星铁托管插件的版本，再启用此插件。"
        )


def plugin_entry(module: str, name: str):
    # 旧版 SDK 与新版同属 5.x；登记能力和内置托管归属决定能否交接。
    if not hasattr(ScriptTypeDecl, "new_user_defaults"):
        return HostUpgradeRequired
    owner = getattr(Config, "script_classes", {}).get("HSR")
    if owner is not None and not issubclass(owner, ScriptEntry):
        return HostUpgradeRequired
    return getattr(import_module(module), name)
