"""从隔离旧档启动真实宿主，使用给定 wheel 或 PyPI 检查 HSR 升级。"""

import argparse
import asyncio
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

SCRIPT = "09d53689-1bde-4eac-b668-5940527ed660"
ACCOUNT = "3ca4e066-7b76-440b-95bf-3a5c86b92595"
QUEUE = "b1091d14-6dd5-45af-ad8e-8c2e243a1d16"
ITEM = "ee14eacc-cd23-40b7-94a6-5dfdae217dcc"


async def exercise(version: str, engines: list[str], first: bool) -> None:
    from app.api import scripts_router
    from app.config import config_manager
    from app.core import Config, Plugin
    from app.utils import io
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    legacy = version == "v1.11"

    def indexed(uid, kind, body):
        index = [{"uid": uid, "type": kind}]
        return (
            {"instances": index, uid: body}
            if legacy
            else {"order": index, "data": {uid: body}}
        )

    def nested(key, value):
        return {"SubConfigsInfo": {key: value}} if legacy else {key: value}

    def old_file(old, new, data):
        io.write_file(Config.config_path / (old if legacy else new), data)

    if first:
        info = {"Name": "HSR migration"}
        for engine in engines:
            root = Path.cwd().parent / engine
            root.mkdir(exist_ok=True)
            info[f"{engine}Path"] = str(root)
        user = {
            "Info": {"Name": "迁移测试", "Base": "independent", "RemainedDay": 8},
            "TaskSwitch": {"DivergentUniverse": True},
            "Data": {"ProxyTimes": 2, "SRARedeemCodeFingerprint": "sample"},
        }
        script = {
            "Info": info,
            "Game": {"Enabled": False},
            "execution_session": {"target": "child_session"},
            **nested("UserData", indexed(ACCOUNT, "HSRUserConfig", user)),
        }
        old_file(
            "ScriptConfig.json", "scripts.yaml", indexed(SCRIPT, "HSRConfig", script)
        )
        old_file(
            "QueueConfig.json",
            "queues.yaml",
            indexed(
                QUEUE,
                "QueueConfig",
                nested(
                    "QueueItem",
                    indexed(ITEM, "QueueItem", {"Info": {"ScriptId": SCRIPT}}),
                ),
            ),
        )
        with sqlite3.connect(Config.database_path) as db:
            db.execute("CREATE TABLE version(v text)")
            db.execute("INSERT INTO version VALUES (?)", (version,))
        db.close()

    await Config.check_data(prepare_plugins=Plugin.initialize)
    try:
        expected = {"hsr_adapter", *(f"hsr_{e.lower()}" for e in engines)}
        enabled = {
            p.info.plugin_name
            for p in Plugin.list_plugins()
            if p.info.state == "enabled"
        }
        assert expected == {name for name in enabled if name.startswith("hsr_")}, (
            enabled
        )
        script = Config.ScriptConfig[SCRIPT]
        assert type(script).__name__ == "HSRConfig" and type(
            script
        ).__module__.startswith("hsr_adapter.")
        assert (
            list(script.users.keys()) == [UUID(ACCOUNT)]
            and script.execution_session.target == "child_session"
        )
        user = script.users[ACCOUNT]
        assert user.Info.Name == "迁移测试" and user.info.name == user.Info.Name
        assert user.Info.RemainedDay == 8 and user.Info.Base == "independent"
        assert (
            user.TaskSwitch.DivergentUniverse
            and user.Data.SRARedeemCodeFingerprint == "sample"
        )
        assert user.Data.ProxyTimes == 2
        assert str(Config.QueueConfig[QUEUE].QueueItem[ITEM].Info.ScriptId) == SCRIPT
        from hsr_adapter.adapter import HSRAdapter

        app = FastAPI()
        app.include_router(scripts_router)
        app.include_router(HSRAdapter.api_router)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            for endpoint in ("capabilities", "managed-config"):
                response = await client.get(
                    f"/api/plugin/hsr_adapter/tools/{endpoint}",
                    params={"scriptId": SCRIPT, "userId": ACCOUNT},
                )
                data = response.json()
                assert response.status_code == 200 and data["code"] == 200, data
                if endpoint == "capabilities":
                    assert set(data["data"]["configured_engines"]) == set(engines), data
                else:
                    assert data["data"]["plan_owner"] == "user", data
            response = await client.post(
                "/api/scripts/user/get", json={"scriptId": SCRIPT, "userId": ACCOUNT}
            )
            payload = response.json()
            assert payload.get("code") == 200 and ACCOUNT in payload["data"], payload
        await config_manager.flush()
        with sqlite3.connect(Config.database_path) as db:
            assert db.execute("SELECT v FROM version").fetchone() == ("v2.3",)
        db.close()
        print(
            "HSR migration OK",
            version,
            engines,
            "first" if first else "restart",
            flush=True,
        )
    finally:
        await Plugin.shutdown()
        await config_manager.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, type=Path)
    parser.add_argument(
        "--wheels", type=Path, help="未发布时传入候选 wheel 目录，缺省走公开包源"
    )
    parser.add_argument("--version", choices=["v1.11", "v2.1", "v2.2"], default="v2.2")
    parser.add_argument(
        "--engines", nargs="*", choices=["SRA", "M7A"], default=["M7A", "SRA"]
    )
    parser.add_argument("--child", choices=["first", "restart"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        asyncio.run(exercise(args.version, args.engines, args.child == "first"))
        return
    host = args.host.resolve()
    if not (host / "app/core/config/manager.py").is_file():
        parser.error("--host 须指向 AUTO-MAS 源码")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(
            map(str, (host, host / "plugins/auto_mas_core/src"))
        ),
        "PYTHONIOENCODING": "utf-8",
        "AUTO_MAS_ENV": "development",
        "AUTO_MAS_ZZZOD_ADAPTER": "0",
    }
    with TemporaryDirectory(prefix="hsr-migration-") as temp:
        root = Path(temp)
        work = root / "MAS"
        work.mkdir()
        env["APPDATA"] = str(root / "appdata")
        if args.wheels:
            overrides = root / "wheels.txt"
            packages = ["adapter", *(e.lower() for e in args.engines)]
            lines = []
            for package in packages:
                (wheel,) = args.wheels.resolve().glob(f"auto_mas_hsr_{package}-*.whl")
                lines.append(f"auto-mas-hsr-{package} @ {wheel.as_uri()}")
            overrides.write_text("\n".join(lines), encoding="utf-8")
            env["UV_OVERRIDE"] = overrides.as_uri()
        for phase in ("first", "restart"):
            subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--host",
                    str(host),
                    "--child",
                    phase,
                    "--version",
                    args.version,
                    "--engines",
                    *args.engines,
                ],
                check=True,
                env=env,
                cwd=work,
            )


if __name__ == "__main__":
    main()
