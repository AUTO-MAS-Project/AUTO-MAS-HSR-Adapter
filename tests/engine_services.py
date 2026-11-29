"""在独立服务注册表上启用 wheel 中的真实引擎。"""

import pytest_asyncio
from auto_mas_core import Plugin
from hsr_m7a.plugin import EnginePlugin as M7A
from hsr_sra.plugin import EnginePlugin as SRA


@pytest_asyncio.fixture
async def engine_services(monkeypatch):
    registry = type(Plugin.services)()
    monkeypatch.setattr(Plugin, "services", registry)
    engines = {}
    for name, plugin_type in (("M7A", M7A), ("SRA", SRA)):
        engine = plugin_type()
        engine.bind_services(registry)
        await engine.on_enable()
        for key, method in engine.provides_services.items():
            registry.register(key, getattr(engine, method), owner=name)
        engines[name] = engine
    yield engines
