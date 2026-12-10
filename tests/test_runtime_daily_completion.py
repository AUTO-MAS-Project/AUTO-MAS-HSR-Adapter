import asyncio
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from hsr_adapter.AutoProxy import HSRAutoProxyTask
from hsr_adapter.config import HSRConfig, HSRUserConfig
from hsr_adapter.expander import HSRExpander
from hsr_adapter.tools.run_model import HSRRunItem
from tests.config_support import activate_config
from tests.support.history import store as store
from tests.support.scheduler import create_runtime_tree

from app.core import Config
from app.task.history_core import TaskHistorySession


@pytest.mark.asyncio
@pytest.mark.parametrize(
    (
        "rewards_outcomes",
        "weekly_outcomes",
        "game_stop",
        "expected_status",
        "expected_proxy_times",
    ),
    [
        (("bad_config",), ("success",), None, "异常", 0),
        (("bad_config",), ("failed", "success"), None, "异常", 0),
        (("failed", "success"), ("success",), None, "完成", 1),
        (("success",), ("failed", "failed"), None, "异常", 1),
        pytest.param(
            ("failed", "success"), (), "delayed", "完成", 1, id="delayed-game-stop"
        ),
        pytest.param(("failed",), (), "blocked", "异常", 0, id="blocked-game-stop"),
    ],
)
async def test_hsr_daily_count_and_account_status_after_retries(
    monkeypatch,
    isolated_app_paths,
    engine_services,
    tmp_path,
    rewards_outcomes,
    weekly_outcomes,
    game_stop,
    expected_status,
    expected_proxy_times,
):
    script_config = await activate_config(
        HSRConfig(Game={"Enabled": game_stop is not None}, Run={"RunTimesLimit": 2})
    )
    user_id = script_config.UserData.add(
        HSRUserConfig, payload={"Info": {"Name": "Test user", "RemainedDay": -1}}
    )
    await script_config.UserData.commit()
    user_config = script_config.UserData[user_id]
    original_date = user_config.Data.LastProxyDate
    script_id = uuid.uuid4()
    monkeypatch.setattr(Config, "ScriptConfig", {script_id: script_config})
    root, script, user = await create_runtime_tree(
        script_id=str(script_id), user_id=str(user_id)
    )
    manager = HSRExpander(script, script_config)
    manager.history = TaskHistorySession(root)
    monkeypatch.setattr(manager, "prepare_m7a_runtime_config", AsyncMock())
    if game_stop is not None:
        game_path = tmp_path / "StarRail.exe"
        game_path.touch()
        old_process_running = True
        window_visible = True

        async def stop_game():
            nonlocal old_process_running, window_visible
            if window_visible or game_stop == "blocked":
                # 退出期间窗口先消失，绑定适配器仍能找到旧进程。
                window_visible = False
                raise RuntimeError("无法确认游戏进程已经关闭")
            old_process_running = False

        async def start_game(*_args, **_kwargs):
            nonlocal window_visible
            if old_process_running:
                raise RuntimeError("无法同时管理多个进程")
            window_visible = True

        start_process = AsyncMock(side_effect=start_game)
        manager.runtime.game_process_manager = SimpleNamespace(
            kill=stop_game, clear=AsyncMock(), open_process=start_process
        )
        for module in ("AutoProxy", "tools.account_switch"):
            monkeypatch.setattr(
                f"hsr_adapter.{module}.has_process_window",
                AsyncMock(side_effect=lambda *_args: window_visible),
            )
        monkeypatch.setattr(
            "hsr_adapter.tools.account_switch.client_executable_path",
            lambda _config, *, device=None: game_path,
        )
        monkeypatch.setattr("hsr_adapter.AutoProxy.HSR_GAME_READY_DELAY_SECONDS", 0)

    manager.run_engines = ("M7A",)
    manager.managed_assignments[str(user_id)] = {"Daily": "M7A"}
    task = HSRAutoProxyTask(manager, user, user_config)
    if game_stop is not None:
        monkeypatch.setattr(
            task._account_switcher, "_wait_after_game_process_detected", AsyncMock()
        )
        monkeypatch.setattr(
            task._account_switcher, "_wait_for_game_process_after_launch", AsyncMock()
        )

    def scripted_module(*, phase, key, outcomes):
        results = iter(outcomes)

        async def run():
            outcome = next(results)
            if outcome == "bad_config":
                raise FileNotFoundError("三月七 config.yaml 不存在")
            return SimpleNamespace(
                success=outcome == "success", error="外部脚本执行失败"
            )

        return HSRRunItem(
            user_name=user.name,
            user_id=str(user_id),
            phase=phase,
            module_key=key,
            module_name=key,
            script="M7A",
            description="三月七执行结果",
            run=run,
        )

    queue = [
        scripted_module(phase="daily", key="Daily", outcomes=("success",)),
        scripted_module(phase="daily", key="ReceiveRewards", outcomes=rewards_outcomes),
    ]
    if weekly_outcomes:
        queue.append(
            scripted_module(
                phase="weekly", key="DivergentUniverse", outcomes=weekly_outcomes
            )
        )
    monkeypatch.setattr(task, "_build_user_queue", lambda **_kwargs: queue)

    await task.run()
    failure = task.error
    assert (failure is None) == (expected_status == "完成")
    await manager._apply_completion_writebacks()
    assert user.status == expected_status
    assert user_config.Data.ProxyTimes == expected_proxy_times
    assert (user_config.Data.LastProxyDate != original_date) is bool(
        expected_proxy_times
    )
    if failure is not None and rewards_outcomes == ("bad_config",):
        assert "已尝试 1 次，不可补跑" in str(failure)
        assert "三月七 config.yaml 不存在" in str(failure)
    if game_stop == "delayed":
        start_process.assert_awaited_once_with(game_path, cwd=game_path.parent)
    elif game_stop == "blocked":
        assert failure is not None
        assert "无法确认游戏进程已经关闭" in str(failure)
        start_process.assert_not_awaited()


@pytest_asyncio.fixture
async def weekly_worker(monkeypatch, store, engine_services, tmp_path):
    monkeypatch.setattr("app.task.history_core.History", store)
    mas = tmp_path / "MAS"
    mas.mkdir()
    monkeypatch.chdir(mas)
    install = tmp_path / "M7A"
    install.mkdir()
    (install / "config.yaml").write_text("{}", encoding="utf-8")
    config = await activate_config(
        HSRConfig(
            Info={"M7APath": install},
            Game={"Enabled": False},
            Run={"RunTimesLimit": 2},
            TaskSwitch={
                "Daily": False,
                "ReceiveRewards": False,
                "DivergentUniverse": True,
                "CurrencyWars": True,
            },
        )
    )
    uid = config.users.add(
        HSRUserConfig, payload={"Info": {"Name": "周常", "Base": "shared"}}
    )
    await config.users.commit()
    account = config.users[uid]
    root, script, user = await create_runtime_tree(
        script_id=str(config.uid), user_id=str(uid)
    )
    manager = HSRExpander(script, config)
    manager.history = TaskHistorySession(root)
    manager.run_engines = ("M7A",)
    manager.managed_assignments[str(uid)] = {
        "DivergentUniverse": "M7A",
        "CurrencyWars": "M7A",
    }
    return HSRAutoProxyTask(manager, user, account)


@pytest.mark.asyncio
@pytest.mark.parametrize("second", ["incomplete", "cancelled", "retried", "disabled"])
async def test_weekly_completion_requires_all_enabled_modules(
    monkeypatch, weekly_worker, second
):
    worker = weekly_worker
    if second == "disabled":
        worker.script_config.TaskSwitch.CurrencyWars = False
        worker.expander.managed_assignments[worker.user_info.user_id].pop(
            "CurrencyWars"
        )
        await worker.script_config.commit()
    attempts = []

    async def run_module(item):
        attempts.append(item.module_key)
        if item.module_key == "DivergentUniverse":
            return SimpleNamespace(
                success=True, output="已达到最高积分 12000，记录时间"
            )
        assert item.module_key == "CurrencyWars"
        if second == "cancelled":
            raise asyncio.CancelledError
        if second == "retried" and attempts.count("CurrencyWars") == 1:
            return SimpleNamespace(success=False, error="等待超时")
        output = (
            "货币战争积分 18000/18000，已领取本次奖励"
            if second == "retried"
            else "退出"
        )
        return SimpleNamespace(success=True, output=output)

    monkeypatch.setattr(worker, "_run_item_with_game_guard", run_module)
    if second == "cancelled":
        with pytest.raises(asyncio.CancelledError):
            await worker.run()
    else:
        await worker.run()
    assert worker.error is None
    await worker.expander._apply_completion_writebacks()
    assert attempts.count("DivergentUniverse") == 1
    assert attempts.count("CurrencyWars") == {"disabled": 0, "retried": 2}.get(
        second, 1
    )
    assert worker.runtime.module_results[0].status == "completed"
    if second == "incomplete":
        assert worker.runtime.module_results[-1].status == "incomplete"
    assert worker.user_config.Data.WeeklyCompletedThisWeek == (
        second in {"retried", "disabled"}
    )


@pytest.mark.asyncio
async def test_failed_post_script_retains_module_evidence_and_records_error(
    monkeypatch, weekly_worker, store
):
    worker = weekly_worker
    worker.script_config.TaskSwitch.CurrencyWars = False
    worker.expander.managed_assignments[worker.user_info.user_id].pop("CurrencyWars")
    await worker.script_config.commit()
    # 已启用的任务后脚本路径为空，宿主执行器会报告失败。
    worker.user_config.Info.IfScriptAfterTask = True
    await worker.user_config.commit()
    send_report = AsyncMock()
    monkeypatch.setattr(
        "hsr_adapter.AutoProxy.Notify.push_statistics_report", send_report
    )
    monkeypatch.setattr(
        worker,
        "_run_item_with_game_guard",
        AsyncMock(
            return_value=SimpleNamespace(
                success=True, output="已达到最高积分 12000，记录时间"
            )
        ),
    )

    await worker.run()
    assert worker.error is not None
    assert worker.user_info.status == "异常"
    [(_, log)] = worker.user_info.iter_history_logs()
    assert "任务后脚本失败" in log.status
    assert "HSR 账号任务完成" in "".join(log.content)
    latest = await store.get_latest_script_results(
        script_names=[worker.script_info.name]
    )
    assert latest[worker.script_info.name][1] == "error"
    send_report.assert_awaited_once()
    assert "|X|" in send_report.await_args.kwargs["payload"].title
    await worker.expander._apply_completion_writebacks()
    assert worker.user_config.Data.WeeklyCompletedThisWeek
    assert worker.runtime.module_results[0].status == "completed"
