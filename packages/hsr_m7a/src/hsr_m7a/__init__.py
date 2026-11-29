"""在宿主解析 PLUGIN 前允许独立导入引擎和共享契约。"""

PLUGIN_API_VERSION = "6"
__all__ = ["PLUGIN", "PLUGIN_API_VERSION"]


def __getattr__(name: str):
    if name == "PLUGIN":
        from hsr_adapter.entry import plugin_entry

        return plugin_entry(__name__ + ".plugin", "EnginePlugin")
    raise AttributeError(name)
