"""主机中断与损坏的旧目录须在重新运行之前处理。"""

import pytest
from hsr_adapter import runtime_snapshot
from hsr_adapter.config import HSRConfig
from hsr_adapter.expander import HSRExpander

from app.models.task import TaskItem, TaskScriptItem


@pytest.mark.asyncio
@pytest.mark.parametrize("snapshot", ["complete", "damaged", "legacy"])
async def test_restart_checks_previous_snapshot_before_reading_native_config(
    isolated_app_paths, engine_services, snapshot, monkeypatch
):
    monkeypatch.delenv("M7A_DATA_DIR", raising=False)
    paths = isolated_app_paths
    installation = paths.work_path / "m7a"
    installation.mkdir()
    (installation / "March7th Assistant.exe").touch()
    source = installation / "config.yaml"
    source.write_bytes(b"temporary: yes\n")
    config = HSRConfig(Info={"M7APath": installation}, Update={"AutoUpdateMode": "Off"})
    await config.activate()
    task = TaskItem()
    await task.activate()
    sid = task.scripts.add(
        TaskScriptItem, payload={"info": {"script_id": str(config.uid)}}
    )
    await task.scripts.commit()
    expander = HSRExpander(task.scripts[sid], config)
    root = paths.data_path / str(config.uid) / "Temp" / "ExternalConfig"
    backup = root / "M7A" / "config.yaml"
    backup.parent.mkdir(parents=True)
    original = b"daily_enable: false\n"
    backup.write_bytes(original)
    if snapshot != "legacy":
        runtime_snapshot.save_manifest(
            root,
            {"M7A": runtime_snapshot.path_identity(installation), "M7A_DATA_DIR": ""},
            [("三月七 config.yaml", source, backup, True)],
        )
        if snapshot == "damaged":
            backup.write_bytes(b"truncated")
    await expander.run()
    if snapshot == "complete":
        assert source.read_bytes() == original
        assert not root.exists()
    else:
        assert "无法验证上次 HSR 运行期备份" in str(expander.error)
        assert source.read_bytes() == b"temporary: yes\n"
        assert backup.read_bytes() == (
            original if snapshot == "legacy" else b"truncated"
        )
