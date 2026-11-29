"""云平台可保留本地引擎路径，独立运行三月七。"""

import json
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from auto_mas_core import Plugin
from hsr_adapter import runtime_snapshot
from hsr_adapter.config import HSRConfig, HSRUserConfig
from hsr_adapter.expander import HSRExpander
from hsr_adapter.tools import account_switch, update
from hsr_m7a.native import M7ANativeControlProvider

from app.models.task import TaskItem, TaskScriptItem, TaskUserItem
from app.task.history_core import TaskHistorySession


@pytest.mark.asyncio
@pytest.mark.parametrize("previous_snapshot", ["none", "client", "damaged-client"])
async def test_cloud_run_with_disabled_sra_and_retained_path(
    isolated_app_paths, engine_services, monkeypatch, previous_snapshot
):
    root = isolated_app_paths.work_path
    mas = root / "mas"
    mas.mkdir()
    monkeypatch.chdir(mas)
    monkeypatch.delenv("M7A_DATA_DIR", raising=False)
    appdata = root / "appdata"
    monkeypatch.setenv("APPDATA", str(appdata))
    Plugin.services.unregister_owner("SRA")
    m7a = root / "m7a"
    for name in ("chrome", "chromedriver"):
        directory = m7a / "3rdparty" / "WebBrowser" / name / "win64" / "135"
        directory.mkdir(parents=True)
        (directory / f"{name}.exe").touch()
    (m7a / "March7th Assistant.exe").touch()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        original_m7a = f"browser_debug_port: {sock.getsockname()[1]}\n".encode()
    config_file = m7a / "config.yaml"
    config_file.write_bytes(original_m7a)

    sra = root / "sra"
    sra.mkdir()
    sra_settings = appdata / "SRA" / "settings.json"
    sra_settings.parent.mkdir(parents=True)
    sra_settings.write_bytes(b'{"original":true}')
    config = HSRConfig(
        Info={"M7APath": m7a, "SRAPath": sra}, Game={"Platform": "Cloud"}
    )
    await config.activate()
    uid = config.users.add(HSRUserConfig, payload={"Info": {"Base": "native"}})
    await config.users.commit()
    task = TaskItem()
    await task.activate()
    sid = task.scripts.add(
        TaskScriptItem, payload={"info": {"script_id": str(config.uid)}}
    )
    await task.scripts.commit()
    script = task.scripts[sid]
    node = script.users.add(
        TaskUserItem, payload={"info": {"user_id": str(uid), "name": "Cloud"}}
    )
    await script.users.commit()
    await task.set_current_index(0)
    expander = HSRExpander(script, config)
    expander.history = TaskHistorySession(task)
    snapshot = expander.temp_path / "ExternalConfig"
    if previous_snapshot != "none":
        # 第一版清单没有平台。它包含 SRA 时必须在交还原件后才能开始云任务。
        (snapshot / "M7A").mkdir(parents=True)
        (snapshot / "SRA").mkdir()
        (snapshot / "M7A/config.yaml").write_bytes(original_m7a)
        (snapshot / "SRA/settings.json").write_bytes(sra_settings.read_bytes())
        targets = [
            ("三月七 config.yaml", config_file, snapshot / "M7A/config.yaml", True)
        ]
        for name in ("settings.json", "cache.json", "configs"):
            source = sra_settings.parent / name
            targets.append(
                (f"SRA {name}", source, snapshot / "SRA" / name, source.exists())
            )
        runtime_snapshot.save_manifest(
            snapshot,
            {
                "M7A": runtime_snapshot.path_identity(m7a),
                "M7A_DATA_DIR": "",
                "SRA": runtime_snapshot.path_identity(sra),
                "SRA_APPDATA": runtime_snapshot.path_identity(sra_settings.parent),
            },
            targets,
        )
        manifest = snapshot / "snapshot.json"
        document = json.loads(manifest.read_bytes())
        document["version"] = 1
        del document["platform"]
        manifest.write_text(json.dumps(document))
        config_file.write_bytes(b"stale: true\n")
        sra_settings.write_bytes(b'{"stale":true}')
        if previous_snapshot == "damaged-client":
            (snapshot / "SRA/settings.json").write_bytes(b"corrupt")
            await expander.run()
            assert "无法验证上次 HSR 运行期备份" in str(expander.error)
            assert config_file.read_bytes() == b"stale: true\n"
            assert sra_settings.read_bytes() == b'{"stale":true}'
            assert manifest.exists()
            return

    async def run_native(_timeout):
        assert sra_settings.read_bytes() == b'{"original":true}'
        assert config_file.read_bytes() == original_m7a
        manifest = json.loads((snapshot / "snapshot.json").read_bytes())
        assert manifest["platform"] == "Cloud" and set(manifest["files"]) == {
            "三月七 config.yaml"
        }
        assert await engine_services["M7A"].teardown_blockers()
        # 独立 SRA 在云任务期间写入的文件应当仍在。
        sra_settings.write_bytes(b'{"external":true}')
        return SimpleNamespace(success=True, summary="", error="")

    session = SimpleNamespace(run=run_native, close=AsyncMock())
    monkeypatch.setattr(
        M7ANativeControlProvider, "open_direct_session", AsyncMock(return_value=session)
    )
    monkeypatch.setattr(
        account_switch.HSRAccountSwitcher, "ensure_cloud_browser", AsyncMock()
    )
    kill = AsyncMock()
    monkeypatch.setattr(account_switch.process, "kill_process", kill)
    query = AsyncMock(return_value=SimpleNamespace(candidate=None))
    monkeypatch.setattr(update, "check_engine_update", query)
    install = AsyncMock(
        return_value=update.UpdateOutcome(engine="M7A", checked=True, updated=False)
    )
    monkeypatch.setattr(update, "update_engine_if_needed", install)

    await expander.check_prefetch(config)
    await expander.run()
    assert expander.error is None, str(expander.error)
    assert script.users[node].status == "完成"
    assert [call.args[0] for call in query.await_args_list] == ["M7A"]
    assert [call.args[0] for call in install.await_args_list] == ["M7A"]
    assert sra_settings.read_bytes() == b'{"external":true}'
    assert not snapshot.exists()
    assert not list((mas / "data" / "HSRBackups" / "native").rglob("SRA"))
    assert all(call.args[0] != sra / "SRA-cli.exe" for call in kill.await_args_list)
    assert not await engine_services["M7A"].teardown_blockers()
