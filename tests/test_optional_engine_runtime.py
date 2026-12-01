from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from auto_mas_core import Plugin
from hsr_adapter import AutoProxy, expander as hsr_manager
from hsr_adapter.config import HSRConfig, HSRUserConfig
from hsr_adapter.tools import account_switch
from hsr_m7a.native import M7ANativeControlProvider
from hsr_m7a.runtime import M7ARunner
from hsr_sra.native import SRANativeControlProvider

from app.core import Config
from app.models.task import TaskItem, TaskScriptItem, TaskUserItem
from app.task.history_core import TaskHistorySession

from tests.config_support import activate_config


@pytest.mark.asyncio
@pytest.mark.parametrize(("engine", "other"), [("M7A", "SRA"), ("SRA", "M7A")])
@pytest.mark.parametrize(
    ("base", "explicit_disabled", "boundary"),
    [
        ("native", False, None),
        ("native", True, None),
        ("independent", False, None),
        ("independent", False, "week"),
        ("independent", False, "quota"),
    ],
)
async def test_local_task_ignores_disabled_engine_path(
    isolated_app_paths,
    engine_services,
    monkeypatch,
    engine,
    other,
    base,
    explicit_disabled,
    boundary,
):
    crosses_week = boundary == "week"
    reached_quota = boundary == "quota"
    root = isolated_app_paths.work_path
    work = root / "mas"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.delenv("M7A_DATA_DIR", raising=False)
    monkeypatch.setenv("APPDATA", str(work / "appdata"))
    Plugin.services.unregister_owner(other)
    executable_names = {"M7A": "March7th Assistant.exe", "SRA": "SRA-cli.exe"}
    roots = {name: root / name for name in executable_names}
    for root in roots.values():
        root.mkdir()
    (roots[engine] / executable_names[engine]).touch()
    if engine == "M7A":
        (roots["M7A"] / "config.yaml").write_text(
            "daily_enable: true\n", encoding="utf-8"
        )
    else:
        profile = work / "appdata" / "SRA" / "configs" / "Default.json"
        profile.parent.mkdir(parents=True)
        profile.write_text("{}", encoding="utf-8")

    config = await activate_config(
        HSRConfig(
            Info={f"{name}Path": root for name, root in roots.items()},
            Game={"Enabled": False},
            Update={"AutoUpdateMode": "Off"},
            Run={"ProxyTimesLimit": 1 if reached_quota else 0},
        )
    )
    account_data = {}
    if crosses_week:
        account_data = {
            "WeeklyCompletedThisWeek": True,
            "WeeklyLastResetWeek": "2026-W48",
        }
    elif reached_quota:
        account_data = {"LastProxyDate": "2026-11-29T21:00:00+04:00", "ProxyTimes": 1}
    uid = config.users.add(
        HSRUserConfig,
        payload={
            "Info": {"Name": "HSR", "Base": base, "Status": True},
            "Control": {other: explicit_disabled},
            "TaskSwitch": {
                "Daily": False,
                "ReceiveRewards": not crosses_week,
                "DivergentUniverse": crosses_week,
                "CurrencyWars": False,
            },
            "Managed": {"TaskMapping": f'{{"ReceiveRewards":"{other}"}}'},
            "Data": account_data,
        },
    )
    await config.users.commit()
    monkeypatch.setattr(Config, "ScriptConfig", {config.uid: config})

    task = TaskItem()
    await task.activate()
    sid = task.scripts.add(
        TaskScriptItem, payload={"info": {"script_id": str(config.uid)}}
    )
    await task.scripts.commit()
    script = task.scripts[sid]
    if reached_quota:
        script._run_days = ("Monday",)
    node = script.users.add(
        TaskUserItem, payload={"info": {"user_id": str(uid), "name": "HSR"}}
    )
    await script.users.commit()
    await task.set_current_index(0)

    native_run = AsyncMock(
        return_value=SimpleNamespace(success=True, summary="", error="")
    )
    native_provider = (
        M7ANativeControlProvider if engine == "M7A" else SRANativeControlProvider
    )
    monkeypatch.setattr(
        native_provider,
        "open_direct_session",
        AsyncMock(return_value=SimpleNamespace(run=native_run, close=AsyncMock())),
    )
    managed_run = AsyncMock(return_value=SimpleNamespace(success=True))
    if engine == "M7A":
        monkeypatch.setattr(M7ARunner, "run_task", managed_run)
    else:
        monkeypatch.setattr(account_switch, "run_sra_single_task", managed_run)
    monkeypatch.setattr(hsr_manager, "disable_sra_windows_notifications", lambda: None)
    kill = AsyncMock()
    monkeypatch.setattr(account_switch.process, "kill_process", kill)

    expander = hsr_manager.HSRExpander(script, config)
    expander.history = TaskHistorySession(task)
    if boundary:
        server_tz = timezone(timedelta(hours=4))
        now = datetime(2026, 11, 29, 23, 59, tzinfo=server_tz)
        monkeypatch.setattr(
            AutoProxy, "_server_day_clock", lambda value=None: value or now
        )
        monkeypatch.setattr(hsr_manager, "_server_day_clock", lambda: now)
        prepare = expander.prepare

        async def prepare_across_week():
            nonlocal now
            await prepare()
            now = datetime(2026, 11, 30, 0, 1, tzinfo=server_tz)

        monkeypatch.setattr(expander, "prepare", prepare_across_week)
    await expander.run()

    if explicit_disabled:
        engine_name = "三月七" if other == "M7A" else " SRA "
        assert f"账号「HSR」所选的{engine_name}原生引擎未启用" in str(expander.error)
        assert not kill.called
        assert not native_run.called
        return

    assert expander.error is None, str(expander.error)
    assert script.users[node].status == "完成"
    assert expander.run_engines == (engine,)
    assert {call.args[0] for call in kill.await_args_list} == {
        roots[engine] / executable_names[engine]
    }
    if base == "native":
        native_run.assert_awaited_once()
    else:
        assert managed_run.await_count >= 1
