"""单引擎可用性、缺失服务报告和同一物理安装的生命周期。"""

import pytest
from auto_mas_core import Plugin
from hsr_adapter.config import HSRConfig
from hsr_adapter.engines import hold_engines
from hsr_adapter.tools.api import build_capabilities
from hsr_adapter.tools.external_locks import (
    acquire_external_path_locks,
    resolve_external_lock_paths,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("engine,other", [("M7A", "SRA"), ("SRA", "M7A")])
async def test_single_engine_and_unload_during_native_operation(
    engine_services, tmp_path, monkeypatch, engine, other
):
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))
    Plugin.services.unregister_owner(other)
    root = tmp_path / "install"
    root.mkdir()
    if engine == "M7A":
        (root / "config.yaml").write_text("daily_enable: true\n", encoding="utf-8")
        (root / "March7th Assistant.exe").touch()
    else:
        profile = tmp_path / "AppData" / "SRA" / "configs" / "Default.json"
        profile.parent.mkdir(parents=True)
        profile.write_text("{}", encoding="utf-8")
        # Version detection is separate from native profile readiness.
    config = HSRConfig(Info={f"{engine}Path": root})
    visible = build_capabilities(config)
    by_engine = {item["engine"]: item for item in visible["adapters"]}
    assert by_engine[engine]["ready"] and not by_engine[other]["ready"]
    assert visible["effective_engines"] == [engine]
    lease = await acquire_external_path_locks(
        resolve_external_lock_paths(config), wait=False
    )
    try:
        assert await engine_services[engine].teardown_blockers()
    finally:
        lease.release()
    assert not await engine_services[engine].teardown_blockers()

    # A configured but disabled provider must not be silently re-assigned.
    both = HSRConfig(Info={"M7APath": root, "SRAPath": root})
    with pytest.raises(RuntimeError, match=other):
        with hold_engines(both, (engine, other)):
            pytest.fail("the incomplete set of providers cannot be acquired")
    assert not await engine_services[engine].teardown_blockers()
