"""回归账号客户端路径与旧分身字段的迁移优先级。"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from app.config import ConfigCollection
from app.core import Config
from app.core.config.upgrade import (
    _absorb_legacy_execution_session,
    migrate_execution_sessions,
)
from app.models.config import GlobalConfig
from hsr_adapter.config import HSRConfig, HSRUserConfig
from hsr_adapter.tools import account_switch
from hsr_adapter.tools.run_model import HSRRuntimeState


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "script_bound", [True, False], ids=["script-A", "script-unbound"]
)
async def test_sra_login_writes_leased_account_client_path(
    tmp_path, monkeypatch, isolated_app_paths, engine_services, script_bound
):
    game_a, game_b = uuid4(), uuid4()
    path_a, path_b = (tmp_path / label / "StarRail.exe" for label in ("A", "B"))
    path_b.parent.mkdir()
    path_b.touch()

    def control(path):
        return SimpleNamespace(
            config=SimpleNamespace(info=SimpleNamespace(type="client", path=path))
        )

    control_a, control_b = control(path_a), control(path_b)
    monkeypatch.setattr(
        Config,
        "GameConfig",
        {
            str(game_a): SimpleNamespace(
                info=control_a.config.info, _control=control_a
            ),
            str(game_b): SimpleNamespace(
                info=control_b.config.info, _control=control_b
            ),
        },
    )
    script_config = HSRConfig(
        game={"game_id": str(game_a)} if script_bound else {},
        Game={"Enabled": True},
    )
    user = HSRUserConfig(game={"game_id": str(game_b)})
    leased_game = Config.GameConfig[str(user.game.game_id)]
    launcher = AsyncMock()
    runtime = HSRRuntimeState(
        log_lines=[],
        completion_writebacks=[],
        device=SimpleNamespace(control=leased_game._control),
        game_process_manager=SimpleNamespace(open_process=launcher),
    )
    switcher = account_switch.HSRAccountSwitcher(
        script_config=script_config, runtime=runtime, append_log=lambda _: None
    )
    monkeypatch.setattr(
        account_switch, "has_process_window", AsyncMock(return_value=False)
    )
    monkeypatch.setattr(switcher, "_wait_for_game_process_after_launch", AsyncMock())
    sra_call = AsyncMock(return_value=SimpleNamespace(success=True))
    monkeypatch.setattr(switcher, "run_sra_task", sra_call)
    temp_files = []

    await switcher.run_start_game(
        user_config=user,
        user_name="test",
        user_id=str(uuid4()),
        script_id=str(uuid4()),
        sra_exe_path=tmp_path / "SRA-cli.exe",
        module_key="login",
        temp_files=temp_files,
        timeout_seconds=60,
    )

    launcher.assert_awaited_once_with(path_b, cwd=path_b.parent)
    (written,) = temp_files
    assert json.loads(written.read_text(encoding="utf-8"))["startGame"][
        "game.path"
    ] == str(path_b)
    assert sra_call.await_args.args[2] == written


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("global_session", "current", "targeted", "expected"),
    [
        ({}, {}, False, "child_session"),
        ({"LegacyMigrated": True, "Targets": []}, {}, False, "main"),
        ({"QueueSessionsMigrated": True, "Targets": []}, {}, False, "main"),
        ({}, {}, "other", "main"),
        ({}, {}, "self", "child_session"),
        ({}, {"execution_session": {"target": "main"}}, False, "main"),
    ],
    ids=[
        "beta-legacy-only",
        "removed-from-targets",
        "migration-complete",
        "other-global-target",
        "self-global-target",
        "explicit-main",
    ],
)
async def test_legacy_hsr_session_respects_host_choices(
    monkeypatch, global_session, current, targeted, expected
):
    script_id = str(uuid4())
    old = {
        "order": [{"uid": script_id, "type": "HSRConfig"}],
        "data": {script_id: {"Run": {"ExecutionSession": "desktop"}, **current}},
    }
    if targeted == "other":
        other_id = str(uuid4())
        old["order"].append({"uid": other_id, "type": "HSRConfig"})
        old["data"][other_id] = {}
        global_session = {"Targets": [other_id]}
    elif targeted == "self":
        global_session = {"Targets": [script_id]}
    setting = GlobalConfig.build(payload={"DesktopSession": global_session})
    await setting.activate()
    monkeypatch.setattr(Config, "setting", setting)
    scripts = ConfigCollection.build([HSRConfig], payload=old)
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    await scripts.activate()
    await _absorb_legacy_execution_session(Config)
    await migrate_execution_sessions(Config)

    if targeted == "other":
        assert scripts[other_id].execution_session.target == "child_session"
    assert scripts[script_id].execution_session.target == expected
    saved = scripts.model_dump(mode="json", context={"audience": "persist"})
    script = saved["data"][script_id]
    assert script["execution_session"]["target"] == expected
    assert "ExecutionSession" not in script.get("Run", {})

    restarted = ConfigCollection.build([HSRConfig], payload=saved)
    await restarted.activate()
    assert restarted[script_id].execution_session.target == expected
