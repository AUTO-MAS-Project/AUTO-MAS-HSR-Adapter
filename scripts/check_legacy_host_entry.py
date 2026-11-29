"""用已构建 wheel 在仍内置 HSR 的旧宿主验证插件加载、拒绝启用及原账号读取。"""

import argparse
import asyncio
import os
import sys
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


async def exercise(plugins: Path) -> None:
    from auto_mas_core import Config, Plugin, PluginPrecheckError

    from app.models.config import HSRConfig, HSRUserConfig
    from app.models.config.plugin import PluginRecord
    from app.task.HSR.api_service import get_capabilities

    await Config.ScriptConfig.activate()
    sid = Config.ScriptConfig.add(HSRConfig, payload={"Info": {"Name": "旧托管"}})
    await Config.ScriptConfig.commit()
    script = Config.ScriptConfig[sid]
    uid = script.UserData.add(HSRUserConfig, payload={"Info": {"Name": "旧账号"}})
    await script.UserData.commit()
    original = script.model_dump(context={"audience": "persist"})

    assert Config.script_classes["HSR"] is HSRConfig
    await Config.plugin_registry.activate()
    for plugin in ("hsr_adapter", "hsr_m7a", "hsr_sra"):
        rid = Config.plugin_registry.add(
            PluginRecord,
            payload={
                "info": {
                    "plugin_name": plugin,
                    "import_name": plugin,
                    "source": "installed",
                }
            },
        )
        await Config.plugin_registry.commit()
        record = Config.plugin_registry[rid]
        record._project_dir = plugins
        await Plugin.load(record)
        assert record.info.state == "disabled", (plugin, record.info.state)
        try:
            await Plugin.enable(record)
        except PluginPrecheckError as error:
            assert "升级 AUTO-MAS 主程序" in str(error), (plugin, error)
        else:
            raise AssertionError(f"{plugin} 在内置 HSR 宿主上被启用")
        assert record.info.state == "disabled" and not record.info.enabled
        print(f"{plugin}: 加载成功；启用提示升级，保持停用")

    assert Config.script_classes["HSR"] is HSRConfig
    assert Config.ScriptConfig[sid].UserData[uid].Info.Name == "旧账号"
    assert script.model_dump(context={"audience": "persist"}) == original
    result = await get_capabilities(str(sid))
    assert result.code == 200, result
    print("原有 HSR 托管、账号及能力查询正常")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, type=Path)
    parser.add_argument("--wheels", required=True, type=Path)
    args = parser.parse_args()
    host, wheels = args.host.resolve(), args.wheels.resolve()
    if not (host / "app/task/HSR/api_service.py").is_file():
        parser.error("--host 须指向仍内置 HSR 的 AUTO-MAS 源码")
    os.environ["AUTO_MAS_ENV"] = "development"
    with TemporaryDirectory(prefix="hsr-legacy-host-") as temporary:
        root = Path(temporary)
        plugins = root / "site-packages"
        for package in ("hsr_adapter", "hsr_m7a", "hsr_sra"):
            [wheel] = wheels.glob(f"auto_mas_{package}-*.whl")
            with ZipFile(wheel) as archive:
                archive.extractall(plugins)
        sys.path[:0] = [
            str(host),
            str(host / "plugins/auto_mas_core/src"),
            str(plugins),
        ]
        os.environ["APPDATA"] = str(root / "AppData")
        with chdir(root):
            from loguru import logger

            try:
                asyncio.run(exercise(plugins))
            finally:
                # Windows 须先关闭宿主日志文件才能移除临时目录。
                logger.remove()


if __name__ == "__main__":
    main()
