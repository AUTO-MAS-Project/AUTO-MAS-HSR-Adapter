"""通过公开 HTTP 与 MCP 验证 HSR 插件工具。"""

import asyncio
import json
from unittest.mock import AsyncMock

import app.api as host_api
import pytest
from app.core.mcp import McpService
from app.plugin.calls import CallGate
from app.plugin.http import HttpRegistry
from auto_mas_core import Config, ConfigCollection, Plugin
from fastapi import FastAPI
from hsr_adapter.adapter import HSRAdapter
from hsr_adapter.api_models import HSRUpdateData
from hsr_adapter.api_service import HSRApiReply
from hsr_adapter.config import HSRConfig, HSRUserConfig
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


@pytest.mark.asyncio
async def test_hsr_tools_follow_plugin_lifecycle_without_panel_session(
    monkeypatch, tmp_path, engine_services
):
    monkeypatch.setenv("AUTO_MAS_ENABLE_MCP", "1")
    monkeypatch.setenv("AUTO_MAS_MCP_WAIT_FOR_HOME", "0")

    stages = tmp_path / "SRA" / "tasks" / "config" / "trailblaze_power.toml"
    stages.parent.mkdir(parents=True)
    stages.write_text(
        '[subtasks.echo_of_war]\nmax_count = 0\nlevels = [{ id = 3, name = "Boss" }]\n',
        encoding="utf-8",
    )
    scripts = ConfigCollection.build([HSRConfig])
    await scripts.activate()
    sid = scripts.add(HSRConfig, payload={"Info": {"SRAPath": str(tmp_path / "SRA")}})
    await scripts.commit()
    script = scripts[sid]
    uid = script.users.add(HSRUserConfig)
    await script.users.commit()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)

    app = FastAPI()
    for name in host_api.__all__:
        app.include_router(getattr(host_api, name))
    registry = HttpRegistry()
    registry.bind_app(app)
    monkeypatch.setattr(Plugin, "http", registry)

    plugin = "hsr_adapter"
    stage_url = "/api/plugin/hsr_adapter/tools/stage-options"
    arguments = {
        "scriptId": str(sid),
        "userId": str(uid),
        "engine": "SRA",
        "slot": "eow",
    }
    expected_tools = {
        "hsr_capabilities",
        "hsr_cloud_login",
        "hsr_managed_config",
        "hsr_sra_profiles",
        "hsr_stage_options",
        "hsr_update",
    }

    mcp = McpService()
    try:
        mcp.start(app)
        await asyncio.wait_for(asyncio.shield(mcp._task), timeout=10)
        async with (
            AsyncClient(
                transport=ASGITransport(app=app), base_url="http://localhost"
            ) as http,
            streamable_http_client("http://localhost/mcp", http_client=http) as streams,
            ClientSession(streams[0], streams[1]) as session,
        ):
            await session.initialize()
            assert expected_tools.isdisjoint(
                tool.name for tool in (await session.list_tools()).tools
            )
            assert (await http.get(stage_url, params=arguments)).status_code == 404

            gate = CallGate()
            registry.mount(plugin, [], router=HSRAdapter.api_router, gate=gate)
            assert expected_tools <= {
                tool.name for tool in (await session.list_tools()).tools
            }
            result = await session.call_tool("hsr_stage_options", arguments)
            missing = json.loads(result.content[0].text)
            assert (missing["code"], missing["message"]) == (
                503,
                "请安装并启用 HSR 托管插件",
            )

            services = Plugin.services
            services.register(
                "hsr.adapter.v1.stage_options",
                gate.wrap(HSRAdapter.stage_options),
                owner=plugin,
            )
            response = await http.get(stage_url, params=arguments)
            response.raise_for_status()
            body = response.json()
            assert body["code"] == 200
            [category] = body["data"]["categories"]
            [option] = category["options"]
            assert option["value"] == "SRA::echo_of_war::3"
            assert category["maxCount"] == option["maxCount"] == 0

            result = await session.call_tool("hsr_stage_options", arguments)
            assert not result.isError
            assert json.loads(result.content[0].text) == body

            update = AsyncMock(
                return_value=HSRApiReply(data=HSRUpdateData(engine="SRA", checked=True))
            )
            services.register("hsr.adapter.v1.update", gate.wrap(update), owner=plugin)
            for payload, action in (({}, "check"), ({"action": "apply"}, "apply")):
                result = await session.call_tool(
                    "hsr_update", {"scriptId": str(sid), "engine": "SRA", **payload}
                )
                assert not result.isError
                update.assert_awaited_with(str(sid), "SRA", action)

            services.unregister_owner(plugin)
            registry.unmount(plugin)
            assert expected_tools.isdisjoint(
                tool.name for tool in (await session.list_tools()).tools
            )
            assert (await http.get(stage_url, params=arguments)).status_code == 404
    finally:
        await mcp.shutdown()
