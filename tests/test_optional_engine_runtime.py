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
@pytest.mark.parametrize(
    ("engine", "base", "explicit_disabled", "scenario"),
    [
        (engine, base, explicit_disabled, scenario)
        for engine in ("M7A", "SRA")
        for base, explicit_disabled, scenario in (
            ("native", False, None),
            ("native", True, None),
            ("independent", False, None),
            ("independent", False, "week"),
            ("independent", False, "quota"),
        )
    ]
    + [
        ("M7A", "independent", False, "switch"),
        ("M7A", "independent", False, "quota-already-switch"),
        ("M7A", "independent", False, "no-work"),
        ("M7A", "independent", False, "weekly-done-switch"),
    ],
)
async def test_local_task_with_a_disabled_engine(
    isolated_app_paths,
    engine_services,
    monkeypatch,
    engine,
    base,
    explicit_disabled,
    scenario,
):
    other = "SRA" if engine == "M7A" else "M7A"
    crosses_week = scenario == "week"
    weekly_done = scenario == "weekly-done-switch"
    reached_quota = scenario in ("quota", "quota-already-switch")
    needs_switch = weekly_done or scenario in (
        "switch",
        "no-work",
        "quota-already-switch",
    )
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
    if crosses_week or weekly_done:
        account_data = {
            "WeeklyCompletedThisWeek": True,
            "WeeklyLastResetWeek": "2026-W48",
        }
    elif reached_quota:
        account_data = {"LastProxyDate": "2026-11-29T21:00:00+04:00", "ProxyTimes": 1}
    account_info = {"Name": "HSR", "Base": base, "Status": True}
    if needs_switch:
        account_info.update(Id="isolated-account", Password="isolated-password")
    uid = config.users.add(
        HSRUserConfig,
        payload={
            "Info": account_info,
            "Control": {other: explicit_disabled},
            "TaskSwitch": {
                "Daily": False,
                "ReceiveRewards": not crosses_week
                and not weekly_done
                and scenario != "no-work",
                "DivergentUniverse": crosses_week or weekly_done,
                "CurrencyWars": False,
            },
            "Managed": {"TaskMapping": f'{{"ReceiveRewards":"{other}"}}'},
            "Data": account_data,
        },
    )
    follows = weekly_done or scenario == "switch"
    if follows:
        next_uid = config.users.add(
            HSRUserConfig,
            payload={
                "Info": {"Name": "后续账号", "Base": "independent", "Status": True},
                "TaskSwitch": {
                    "Daily": False,
                    "ReceiveRewards": True,
                    "DivergentUniverse": False,
                    "CurrencyWars": False,
                },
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
    if reached_quota or needs_switch:
        script._run_days = ("Monday",)
    node = script.users.add(
        TaskUserItem, payload={"info": {"user_id": str(uid), "name": "HSR"}}
    )
    if follows:
        next_node = script.users.add(
            TaskUserItem,
            payload={"info": {"user_id": str(next_uid), "name": "后续账号"}},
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
    if crosses_week or weekly_done or reached_quota:
        server_tz = timezone(timedelta(hours=4))
        now = datetime(2026, 11, 29, 23, 59, tzinfo=server_tz)
        monkeypatch.setattr(
            AutoProxy, "_server_day_clock", lambda value=None: value or now
        )
        monkeypatch.setattr(hsr_manager, "_server_day_clock", lambda: now)
        if crosses_week or scenario == "quota":
            prepare = expander.prepare

            async def prepare_across_week():
                nonlocal now
                await prepare()
                now = datetime(2026, 11, 30, 0, 1, tzinfo=server_tz)

            monkeypatch.setattr(expander, "prepare", prepare_across_week)
    before = config.users[uid].Data.model_dump(mode="json")
    await expander.run()

    if follows:
        assert expander.error is None, str(expander.error)
        assert script.users[next_node].status == "完成"
        managed_run.assert_awaited_once()
        assert {call.args[0] for call in kill.await_args_list} == {
            roots["M7A"] / executable_names["M7A"]
        }
        assert config.users[uid].Data.model_dump(mode="json") == before
        if weekly_done:
            assert script.users[node].status == "完成"
            assert "本轮无需执行，已跳过" in script.users[node].info.result
        else:
            assert script.users[node].status == "异常"
            assert "本地切号需要可用的 SRA 引擎" in script.users[node].info.result
        return

    if scenario in ("no-work", "quota-already-switch"):
        assert expander.error is None, str(expander.error)
        assert script.users[node].status == (
            "跳过" if reached_quota else "完成"
        )
        if scenario == "no-work":
            kill.assert_not_called()
        managed_run.assert_not_called()
        assert config.users[uid].Data.model_dump(mode="json") == before
        return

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
