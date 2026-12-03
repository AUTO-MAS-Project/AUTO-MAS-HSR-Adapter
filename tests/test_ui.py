"""验证 HSR 原生前端产物挂载与 wheel 分发。"""

import subprocess
from pathlib import Path
from shutil import copy2, copytree
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import hsr_adapter
import pytest
from fastapi import FastAPI
from hsr_adapter.adapter import HSRAdapter
from hsr_adapter.config import HSRConfig
from httpx import ASGITransport, AsyncClient

from app.api import plugin_router
from app.api._config_editors import config_editor_context
from app.config import ConfigCollection, config_manager
from app.core import Config, Plugin
from app.models.config import PluginRecord, PluginRegistryCollection
from app.plugin.calls import CallGate
from app.plugin.frontend import MountedFrontend
from app.plugin.http import HttpRegistry
from app.plugin.types import PluginState

NAME = "hsr_adapter"
PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "packages" / NAME
PACKAGE = Path(hsr_adapter.__file__).resolve().parent
UI = PACKAGE / "ui"


def test_panel_javascript():
    js_files = sorted(UI.glob("*.js"))
    assert [p.name for p in js_files] == ["account.js", "installation.js"]
    for path in js_files:
        subprocess.run(["node", "--check", str(path)], check=True)
        source = path.read_text(encoding="utf-8")
        assert "panel.request(" in source
        assert "panel.saveConfig(" in source
        assert "fetch(" not in source
        assert "/api/scripts/hsr/" not in source


@pytest.mark.asyncio
async def test_native_hsr_panels_served(monkeypatch):
    scripts = ConfigCollection.build([HSRConfig])
    registry = PluginRegistryCollection.build()
    await scripts.activate()
    await registry.activate()
    record_id = registry.add(
        PluginRecord,
        payload={"info": {"plugin_name": NAME, "state": PluginState.ENABLED}},
    )
    await registry.commit()
    adapter = HSRAdapter()
    record = registry[record_id]
    record._plugin_cls = HSRAdapter
    record._plugin = adapter
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    monkeypatch.setitem(config_manager._collections, "ScriptConfig", scripts)
    monkeypatch.setattr(Config, "plugin_registry", registry)
    monkeypatch.setattr(Plugin, "script_types", {record.uid: HSRAdapter.decl})

    gate = CallGate()
    monkeypatch.setitem(Plugin._calls, record.uid, gate)
    frontend = MountedFrontend.load(
        PACKAGE, NAME, "HSR", None, gate, block_pages={"installation", "account"}
    )
    assert frontend is not None
    assert frontend.diagnostics == []
    assert frontend.block_pages == {"installation", "account"}

    app = FastAPI()
    app.include_router(plugin_router)
    http = HttpRegistry()
    monkeypatch.setattr(Plugin, "http", http)
    http.bind_app(app)
    http.mount(NAME, [], router=HSRAdapter.api_router, frontend=frontend, gate=gate)

    root = f"/api/plugin/{NAME}/ui/{frontend.revision}"
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        for page in ("account", "installation"):
            page_info = frontend.pages[page]["web"]
            assert page_info.panelApi == 2
            assert page_info.entry == f"{page}.js"
            assert page_info.styles == ["editor.css"]

            js_resp = await client.get(f"{root}/{page}.js")
            assert js_resp.status_code == 200
            assert js_resp.headers["Content-Type"].startswith("text/javascript")
            assert "__AUTO_MAS_PLUGIN_MODULE__" in js_resp.text
            assert "__AUTO_MAS_HOST__" in js_resp.text

            assert (await client.get(f"{root}/{page}.html")).status_code == 404

        css_resp = await client.get(f"{root}/editor.css")
        assert css_resp.status_code == 200
        assert css_resp.headers["Content-Type"].startswith("text/css")

    script_uid, script = await Config.add_script("HSR")
    _, user = await Config.add_user(str(script_uid))
    assert any(
        getattr(block, "pageId", None) == "installation"
        for block in config_editor_context(script).blocks
    )
    assert any(
        getattr(block, "pageId", None) == "account"
        for block in config_editor_context(user).blocks
    )


def test_wheel_contains_ui_assets():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        sources = root / "sources"
        sources.mkdir()
        for filename in ("pyproject.toml", "README.md", "LICENSE"):
            copy2(PACKAGE_ROOT / filename, sources)
        copytree(PACKAGE_ROOT / "src" / NAME, sources / "src" / NAME)
        subprocess.run(
            ["uv", "build", "--wheel", "--out-dir", str(root), str(sources)],
            check=True,
        )
        wheel = next(root.glob("*.whl"))
        with ZipFile(wheel) as archive:
            names = set(archive.namelist())
            assert {
                f"{NAME}/ui/manifest.json",
                f"{NAME}/ui/account.js",
                f"{NAME}/ui/installation.js",
                f"{NAME}/ui/editor.css",
            } <= names
            for removed in (
                "account.html",
                "installation.html",
                "common.js",
                "fields.js",
                "stages.js",
            ):
                assert f"{NAME}/ui/{removed}" not in names
