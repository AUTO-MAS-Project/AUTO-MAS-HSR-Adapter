"""验证插件 MCP/插件 HTTP 工具，并确认宿主旧 HSR HTTP/旧 MCP 工具名已退役。"""

import asyncio
import json
from unittest.mock import AsyncMock, call

import app.api as host_api
import app.core.mcp as mcp_module
import pytest
from app.core import Plugin, Publisher
from app.core.mcp import McpService
from app.plugin.calls import CallGate
from app.plugin.errors import PluginBusyError
from app.plugin.http import HttpRegistry
from fastapi import FastAPI
from hsr_adapter.adapter import HSRAdapter
from hsr_adapter.api_models import (
    HSRCapabilitiesData,
    HSRCloudLoginData,
    HSRManagedConfigData,
    HSRSRAProfilesData,
    HSRStageOptionsData,
    HSRUpdateData,
)
from hsr_adapter.api_service import HSRApiReply
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

PLUGIN = "hsr_adapter"
LEGACY = "/api/scripts/hsr"  # 已退役路径，仅用于断言 404
TOOLS = "/api/plugin/hsr_adapter/tools"
MISSING = {
    "code": 503,
    "status": "error",
    "message": "请安装并启用 HSR 托管插件",
    "data": None,
}


@pytest.mark.asyncio
async def test_hsr_tools_match_legacy_http_without_panel_session(monkeypatch):
    monkeypatch.setenv("AUTO_MAS_ENABLE_MCP", "1")
    monkeypatch.setenv("AUTO_MAS_MCP_WAIT_FOR_HOME", "0")
    monkeypatch.setattr(Publisher, "send", AsyncMock(return_value=False))
    services = type(Plugin.services)()
    monkeypatch.setattr(Plugin, "services", services)

    app = FastAPI()
    for name in host_api.__all__:
        app.include_router(getattr(host_api, name))
    registry = HttpRegistry()
    registry.bind_app(app)
    monkeypatch.setattr(Plugin, "http", registry)

    script = {"scriptId": "script"}
    account = {**script, "userId": "account"}
    calls = (
        (
            "GET",
            "capabilities",
            script,
            ("script",),
            HSRCapabilitiesData(available=True),
        ),
        (
            "GET",
            "managed-config",
            account,
            ("script", "account"),
            HSRManagedConfigData(plan_owner="user"),
        ),
        (
            "GET",
            "stage-options",
            {**account, "engine": "SRA", "slot": "eow"},
            ("script", "SRA", "account"),
            HSRStageOptionsData(engine="SRA"),
        ),
        (
            "GET",
            "sra-profiles",
            script,
            ("script",),
            HSRSRAProfilesData(root="configs", auto_id="Default", selected="Default"),
        ),
        (
            "POST",
            "update",
            {**script, "engine": "SRA"},
            ("script", "SRA", "check"),
            HSRUpdateData(engine="SRA", checked=True),
        ),
        (
            "POST",
            "cloud-login",
            account,
            ("script", "account"),
            HSRCloudLoginData(logged_in=True),
        ),
    )
    expected_tools = {f"hsr_{path.replace('-', '_')}" for _, path, *_ in calls}
    retired_hsr_tools = {
        f"get_hsr_{name}_api_api_scripts_hsr_{name}_get"
        for name in ("capabilities", "managed_config", "stage_options", "sra_profiles")
    }

    mcp = McpService()
    try:
        mcp.start(app)
        await asyncio.wait_for(asyncio.shield(mcp._task), timeout=10)
        assert mcp.status().state == "ready"
        async with (
            AsyncClient(
                transport=ASGITransport(app=app), base_url="http://localhost"
            ) as http,
            streamable_http_client("http://localhost/mcp", http_client=http) as streams,
            ClientSession(streams[0], streams[1]) as session,
        ):
            await session.initialize()
            original_tools = {tool.name for tool in (await session.list_tools()).tools}
            assert retired_hsr_tools.isdisjoint(original_tools)
            assert original_tools.isdisjoint(expected_tools)
            assert retired_hsr_tools.isdisjoint(mcp_module.MCP_INCLUDED_OPERATIONS)
            assert retired_hsr_tools.isdisjoint(mcp_module.included_operations(app))
            response = await http.get(f"{LEGACY}/capabilities", params=script)
            assert response.status_code == 404
            response = await http.get(f"{TOOLS}/capabilities", params=script)
            assert response.status_code == 404
            assert response.json()["message"] == "插件未挂载接口"

            gate = CallGate()
            registry.mount(PLUGIN, [], router=HSRAdapter.api_router, gate=gate)
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert tools.keys() == original_tools | expected_tools

            mocks = {}
            for method, path, arguments, service_args, data in calls:
                operation = path.replace("-", "_")
                name = f"hsr_{operation}"
                assert tools[name].inputSchema["properties"].keys() >= arguments.keys()
                result = await session.call_tool(name, arguments)
                assert json.loads(result.content[0].text) == MISSING

                service = AsyncMock(return_value=HSRApiReply(data=data))
                mocks[operation] = service
                services.register(
                    f"hsr.adapter.v1.{operation}", gate.wrap(service), owner=PLUGIN
                )
                request_data = {"params" if method == "GET" else "json": arguments}
                public = await http.request(method, f"{TOOLS}/{path}", **request_data)
                result = await session.call_tool(name, arguments)
                assert not result.isError
                assert public.status_code == 200
                assert json.loads(result.content[0].text) == public.json()
                assert public.json()["data"] == data.model_dump()
                assert service.await_args_list == [call(*service_args)] * 2

            result = await session.call_tool(
                "hsr_update", {**script, "engine": "SRA", "action": "apply"}
            )
            assert not result.isError
            mocks["update"].assert_awaited_with("script", "SRA", "apply")

            busy = AsyncMock(side_effect=PluginBusyError("插件正在释放"))
            services.register("hsr.adapter.v1.capabilities", busy, owner=PLUGIN)
            result = await session.call_tool("hsr_capabilities", script)
            assert json.loads(result.content[0].text) == {
                **MISSING,
                "message": "插件正在释放",
            }

            services.unregister_owner(PLUGIN)
            registry.unmount(PLUGIN)
            assert {
                tool.name for tool in (await session.list_tools()).tools
            } == original_tools
            result = await session.call_tool("hsr_capabilities", script)
            assert result.isError
            assert "hsr_capabilities" in result.content[0].text
            response = await http.get(f"{LEGACY}/capabilities", params=script)
            assert response.status_code == 404
    finally:
        await mcp.shutdown()
