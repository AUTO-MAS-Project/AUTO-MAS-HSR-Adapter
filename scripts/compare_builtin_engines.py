"""与内置 HSR 对照两个引擎的编辑数据、关卡和四个模块的运行配置。

使用装有宿主开发依赖的 Python，在本仓根运行
    python scripts/compare_builtin_engines.py <仍包含内置 HSR 的 AUTO-MAS 源码目录>
基线为 AUTO-MAS 8762e190e。所有样例文件均构造在同一个临时目录，不启动游戏或脚本。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from contextlib import chdir
from pathlib import Path


async def compare(baseline: Path, root: Path) -> None:
    if not (baseline / "app/task/HSR/tools/m7a_config.py").is_file():
        raise ValueError(f"目录中没有内置 HSR 实现：{baseline}")
    project = Path(__file__).resolve().parents[1]
    sys.path[:0] = [
        str(baseline),
        str(baseline / "plugins/auto_mas_core/src"),
        *(str(src) for src in sorted((project / "packages").glob("*/src"))),
    ]
    from auto_mas_core import Plugin
    from hsr_adapter.shared.modules import HSR_TASK_MODULES as migrated_modules
    from hsr_adapter.tools import api as new_api
    from hsr_m7a import config as new_m7a
    from hsr_m7a.plugin import EnginePlugin as M7A
    from hsr_sra import runtime as new_sra
    from hsr_sra.plugin import EnginePlugin as SRA

    from app.models.config import HSRConfig, HSRUserConfig
    from app.task.HSR.task_mapping import HSR_TASK_MODULES
    from app.task.HSR.tools import api as old_api
    from app.task.HSR.tools import m7a_config as old_m7a
    from app.task.HSR.tools import sra_runtime as old_sra

    mroot = root / "m7a"
    sroot = root / "sra"
    (mroot / "assets/config").mkdir(parents=True)
    (sroot / "tasks/config").mkdir(parents=True)
    aroot = root / "AppData"
    (aroot / "SRA/configs").mkdir(parents=True)
    os.environ["APPDATA"] = str(aroot)
    native_m7a = "reward_quest_enable: true\nrelic_obtain: true\nborrow_enable: true\nbuild_target_enable: true\nredemption_code: ABC\n"
    (mroot / "config.yaml").write_text(native_m7a)
    (mroot / "assets/config/config.example.yaml").write_text(native_m7a)
    (mroot / "assets/config/instance_names.json").write_text(
        json.dumps({"侵蚀隧洞": ["stage"]})
    )
    (mroot / "assets/config/instance_drops.json").write_text("{}")
    (sroot / "tasks/config/trailblaze_power.toml").write_text(
        '[subtasks.calyx_golden]\nlevels = [{id=7,name="stage",result="drop"}]\n'
    )
    native_sra = {
        "trailblazePower": {
            "enabled": True,
            "activity.enabled": True,
            "replenish.times": 3,
            "useBuildTarget": True,
        },
        "receiveRewards": {"redeemCodes": "ABC", "rewards.redeemCode": True},
        "cosmicStrife": {"currencyWars.runtimes": 2, "divergentUniverse.mode": 0},
    }
    (aroot / "SRA/configs/Default.json").write_text(json.dumps(native_sra))
    actual = HSRConfig(
        Info={"M7APath": mroot, "SRAPath": sroot, "SRAProfile": "Missing"},
        Game={"Enabled": False},
        Update={"AutoUpdateMode": "Off"},
    )
    account = HSRUserConfig(
        Info={"Base": "independent"},
        Managed={
            "Options": json.dumps(
                {
                    "M7A": {"Daily": {"borrow_enable": False, "bad_field": True}},
                    "SRA": {
                        "Daily": {"replenish.times": 9, "useBuildTarget": "invalid"}
                    },
                }
            )
        },
    )
    for name, cls in [("M7A", M7A), ("SRA", SRA)]:
        provider = cls()
        await provider.on_enable()
        for key, method in provider.provides_services.items():
            Plugin.services.register(key, getattr(provider, method), owner=name)
    cases = [
        (
            "capabilities",
            old_api.build_capabilities,
            new_api.build_capabilities,
            [actual],
        ),
        (
            "managed/user",
            old_api.build_managed_config,
            new_api.build_managed_config,
            [actual, account],
        ),
        (
            "managed/script",
            old_api.build_managed_config,
            new_api.build_managed_config,
            [actual],
        ),
        (
            "SRA profiles",
            old_api.build_sra_profiles,
            new_api.build_sra_profiles,
            [actual],
        ),
    ]
    for name in ("M7A", "SRA"):
        cases.append(
            (
                name + " stage options",
                old_api.build_stage_options,
                new_api.build_stage_options,
                [actual, name],
            )
        )
    for label, old, new, args in cases:
        a = old(*args)
        b = new(*args)
        if a != b:
            raise AssertionError((label, a, b))
        print(label, "OK")
    for oldmodule, newmodule in zip(HSR_TASK_MODULES, migrated_modules):
        a = old_sra.build_sra_module_config(oldmodule, actual, account, plan=account)
        b = new_sra.build_sra_module_config(newmodule, actual, account, plan=account)
        assert a == b, oldmodule.key
        print("SRA command config", oldmodule.key, "OK")
    for name, params in [
        (
            "build_m7a_daily_patch",
            dict(
                script_config=actual,
                daily_eow_enabled=False,
                main_stage=None,
                eow_name=None,
            ),
        ),
        (
            "build_receive_rewards_patch",
            dict(script_config=actual, redeem_codes_enabled=True),
        ),
        ("build_divergent_universe_patch", None),
        ("build_currency_wars_patch", None),
    ]:
        if params is not None:
            args = [account]
            kw = params
        elif name == "build_divergent_universe_patch":
            args = [actual, account]
            kw = {"ornament_stage_name": None}
        else:
            args = [account]
            kw = dict(script_config=actual, ornament_stage_name=None, plan=account)
        assert getattr(old_m7a, name)(*args, **kw) == getattr(new_m7a, name)(
            *args, **kw
        ), name
        print(name, "OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    baseline = parser.parse_args().baseline.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        sandbox = Path(tmp)
        app_root = sandbox / "host"
        engine_root = sandbox / "installations"
        app_root.mkdir()
        engine_root.mkdir()
        with chdir(app_root):
            try:
                asyncio.run(compare(baseline, engine_root))
            finally:
                from loguru import logger

                logger.remove()
