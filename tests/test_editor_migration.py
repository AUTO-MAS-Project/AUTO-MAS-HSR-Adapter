"""HSR 旧账号、共享计划和通知随插件保存及重载保持身份。"""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.config import config_manager
from app.models.config.plugin import PluginRecord, PluginRegistryCollection
from auto_mas_core import Config, ConfigCollection, Plugin
from fastapi import FastAPI
from hsr_adapter.adapter import HSRAdapter
from hsr_adapter.config import HSRConfig, HSRUserConfig
from httpx import ASGITransport, AsyncClient


@pytest.mark.asyncio
async def test_old_hsr_account_roundtrip_and_sdk_partial_write():
    sid, uid, wid = [uuid4() for _ in range(3)]

    def collection(tag, identifier, data):
        return {
            "order": [{"uid": str(identifier), "type": tag}],
            "data": {str(identifier): data},
        }

    old = collection(
        "HSRConfig",
        sid,
        {
            "Info": {"Name": "星铁"},
            "UserData": collection(
                "HSRUserConfig",
                uid,
                {
                    "Info": {"Name": "一号", "Status": False},
                    "Notify": {"IfSendMail": True, "ToAddress": "test@example.invalid"},
                    "Notify_CustomWebhooks": collection(
                        "Webhook", wid, {"Info": {"Name": "测试"}}
                    ),
                    "Data": {"ProxyTimes": 9},
                    "Managed": {"Options": '{"M7A":{"Daily":{"test":false}}}'},
                },
            ),
        },
    )
    assert Config.GameConfig is not None and Config.PlanConfig is not None
    scripts = ConfigCollection.build([HSRConfig], payload=old)
    await scripts.activate()
    account = scripts[sid].users[uid]
    assert account.Info.Base == "independent"
    assert account.info.name == "一号" and account.info.enabled is False
    assert (
        account.notify.if_send_mail
        and account.Notify_CustomWebhooks[wid].Info.Name == "测试"
    )
    await account.update(
        HSRUserConfig.model_validate({"info": {"name": "二号", "mode": "脚本"}})
    )
    with pytest.raises(ValueError):
        HSRUserConfig.model_validate(
            {"info": {"enabled": True}, "Info": {"Status": False}}
        )
    assert (
        account.Info.Base == "shared"
        and account.Info.Name == account.info.name == "二号"
    )
    doc = scripts.model_dump(context={"audience": "persist"})
    assert (
        doc["data"][str(sid)]["UserData"]["order"]
        == old["data"][str(sid)]["UserData"]["order"]
    )
    restored = ConfigCollection.build([HSRConfig], payload=doc)
    await restored.activate()
    saved = restored[sid].users[uid]
    assert saved.Notify_CustomWebhooks[wid].Info.Name == "测试"
    assert (
        saved.Managed.Options == account.Managed.Options and saved.Data.ProxyTimes == 9
    )
    assert saved.Info.Name == account.Info.Name and saved.Info.Base == "shared"


@pytest.mark.asyncio
@pytest.mark.parametrize("engine,other", [("M7A", "SRA"), ("SRA", "M7A")])
@pytest.mark.parametrize("other_state", ["missing", "disabled", "removed"])
async def test_single_engine_editor_ignores_unavailable_engine_path(
    isolated_app_paths,
    engine_services,
    monkeypatch,
    tmp_path,
    engine,
    other,
    other_state,
):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.delenv("M7A_DATA_DIR", raising=False)
    Plugin.services.unregister_owner(other)
    for name in ("M7A", "SRA"):
        (tmp_path / name).mkdir()
    if engine == "M7A":
        (tmp_path / "M7A" / "config.yaml").write_text(
            "daily_enable: true\n", encoding="utf-8"
        )
        (tmp_path / "M7A" / "March7th Assistant.exe").touch()
    else:
        profile = tmp_path / "appdata" / "SRA" / "configs" / "Default.json"
        profile.parent.mkdir(parents=True)
        profile.write_text("{}", encoding="utf-8")

    registry = PluginRegistryCollection.build([PluginRecord])
    await registry.activate()
    registry.add(
        PluginRecord,
        payload={
            "info": {
                "plugin_name": f"hsr_{engine.lower()}",
                "enabled": True,
                "state": "enabled",
            }
        },
    )
    if other_state == "disabled":
        registry.add(
            PluginRecord,
            payload={"info": {"plugin_name": f"hsr_{other.lower()}", "enabled": False}},
        )
    await registry.commit()
    monkeypatch.setattr(Config, "plugin_registry", registry)
    if other_state == "removed":
        monkeypatch.setattr(
            Config,
            "setting",
            SimpleNamespace(
                plugin=SimpleNamespace(uninstalled=[f"hsr_{other.lower()}"])
            ),
        )

    scripts = ConfigCollection.build([HSRConfig])
    await scripts.activate()
    sid = scripts.add(
        HSRConfig,
        payload={"Info": {f"{name}Path": tmp_path / name for name in ("M7A", "SRA")}},
    )
    await scripts.commit()
    script = scripts[sid]
    uid = script.users.add(HSRUserConfig, payload={"Info": {"Base": "independent"}})
    await script.users.commit()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)

    monkeypatch.setattr(Plugin, "validate_frontend_activation", lambda *_: object())
    monkeypatch.setattr(
        Plugin, "frontend_block_pages", lambda _: ("installation", "account")
    )
    app = FastAPI()
    app.include_router(HSRAdapter.api_router)
    headers = {
        "x-plugin-ui-provider": "hsr_adapter",
        "x-plugin-ui-activation": "test",
        "x-plugin-ui-script": str(sid),
    }
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        for page in ("account", "installation"):
            response = await client.get(f"/api/plugin/hsr_adapter/{page}")
            assert response.status_code == 403
        response = await client.get(
            "/api/plugin/hsr_adapter/installation",
            headers={**headers, "x-plugin-ui-page": "installation"},
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["engines"] == {
            engine: "enabled",
            other: "missing" if other_state == "missing" else "manual",
        }
        assert data["capabilities"]["configured_engines"] == ["M7A", "SRA"]
        assert data["capabilities"]["effective_engines"] == [engine]

        headers.update({"x-plugin-ui-page": "account", "x-plugin-ui-user": str(uid)})
        response = await client.get("/api/plugin/hsr_adapter/account", headers=headers)
        assert response.status_code == 200, response.text
        plan = response.json()["managed"]
        assert plan["tasks"] and all(
            task["engines"] == [engine] for task in plan["tasks"]
        )
        assert set(plan["task_mapping"].values()) == {engine}

        response = await client.post(
            "/api/plugin/hsr_adapter/source",
            headers=headers,
            json={"mode": "native"},
        )
        assert response.status_code == 200, response.text
        assert getattr(script.users[uid].Control, engine)
        assert not getattr(script.users[uid].Control, other)


@pytest.mark.asyncio
async def test_editor_plan_source_and_echo_of_war_survive_account_reload(
    isolated_app_paths, engine_services, monkeypatch, tmp_path
):
    install = tmp_path / "M7A"
    install.mkdir()
    (install / "March7th Assistant.exe").touch()
    native_config = install / "config.yaml"
    native_config.write_text("daily_enable: true\n", encoding="utf-8")
    path = tmp_path / "hsr-scripts.yaml"
    scripts = ConfigCollection.build([HSRConfig], file=path)
    await scripts.activate()
    sid = scripts.add(HSRConfig, payload={"Info": {"M7APath": install}})
    await scripts.commit()
    script = scripts[sid]
    uid = script.users.add(HSRUserConfig, payload={"Info": {"Base": "native"}})
    await script.users.commit()
    account = script.users[uid]
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    monkeypatch.setattr(Plugin, "validate_frontend_activation", lambda *_: object())
    monkeypatch.setattr(Plugin, "frontend_block_pages", lambda _: ("account",))

    app = FastAPI()
    app.include_router(HSRAdapter.api_router)
    headers = {
        "x-plugin-ui-provider": "hsr_adapter",
        "x-plugin-ui-activation": "test",
        "x-plugin-ui-page": "account",
        "x-plugin-ui-script": str(sid),
        "x-plugin-ui-user": str(uid),
    }
    toggle = {"action": "toggle", "module": "Daily", "engine": "M7A"}

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test/api/plugin/hsr_adapter",
        headers=headers,
    ) as client:
        (await client.post("source", json={"mode": "shared"})).raise_for_status()
        (
            await client.post(
                "plan", json={**toggle, "owner": "shared", "value": False}
            )
        ).raise_for_status()
        assert script.TaskSwitch.Daily is False
        assert account.TaskSwitch.Daily is True

        (await client.post("source", json={"mode": "independent"})).raise_for_status()
        view = (await client.get("account")).raise_for_status().json()
        assert view["plan"]["TaskSwitch"]["Daily"] is True
        rejected = await client.post(
            "plan", json={**toggle, "owner": "shared", "value": True}
        )
        assert rejected.status_code == 409
        assert script.TaskSwitch.Daily is False

        (
            await client.post(
                "plan", json={**toggle, "owner": "independent", "value": False}
            )
        ).raise_for_status()
        (await client.post("source", json={"mode": "shared"})).raise_for_status()
        (
            await client.post("plan", json={**toggle, "owner": "shared", "value": True})
        ).raise_for_status()
        assert account.TaskSwitch.Daily is False
        assert native_config.read_text(encoding="utf-8") == "daily_enable: true\n"

        (
            await client.post("progress", json={"kind": "EchoOfWar", "completed": True})
        ).raise_for_status()

        await config_manager.flush()
        config_manager.unregister_root(scripts)
        restored = ConfigCollection.build([HSRConfig], file=path)
        await restored.activate()
        monkeypatch.setattr(Config, "ScriptConfig", restored)
        view = (await client.get("account")).raise_for_status().json()
        assert view["mode"] == "shared"
        assert view["plan"]["TaskSwitch"]["Daily"] is True
        assert restored[sid].users[uid].TaskSwitch.Daily is False
        assert view["progress"]["EchoOfWarCompletedThisWeek"] is True
        assert view["progress"]["EchoOfWarLastResetWeek"] == view["week"]
