"""星穹铁道托管。引擎可导入共享契约而不启动托管执行链。"""

PLUGIN_API_VERSION = "6"


def __getattr__(name: str):
    if name == "PLUGIN":
        from .adapter import HSRAdapter

        return HSRAdapter
    raise AttributeError(name)
