"""HSR 旧账号、共享计划和通知随插件保存及重载保持身份。"""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from auto_mas_core import Config, ConfigCollection
from hsr_adapter.config import HSRConfig, HSRUserConfig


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
async def test_first_path_respects_previous_plugin_choice(monkeypatch):
    from hsr_adapter import editor

    from app.models.config.plugin import PluginRecord, PluginRegistryCollection

    records = PluginRegistryCollection.build([PluginRecord])
    await records.activate()
    removed = []
    monkeypatch.setattr(
        editor,
        "Config",
        SimpleNamespace(
            plugin_registry=records,
            setting=SimpleNamespace(plugin=SimpleNamespace(uninstalled=removed)),
        ),
    )
    assert editor._engine_state("M7A") == "missing"
    removed.append("hsr_m7a")
    assert editor._engine_state("M7A") == "manual"
    assert editor._engine_state("SRA") == "missing"
    uid = records.add(
        PluginRecord, payload={"info": {"plugin_name": "hsr_sra", "enabled": False}}
    )
    await records.commit()
    assert editor._engine_state("SRA") == "manual"
    records[uid].info.enabled = True
    await records[uid].commit()
    assert editor._engine_state("SRA") == "missing"
    records[uid].info.state = "enabled"
    await records[uid].commit()
    assert editor._engine_state("SRA") == "enabled"
