import pytest
from auto_mas_core import Config, Plugin
from auto_mas_core.host.utils_common_config.restore import RestoreContext
from hsr_adapter import runtime_snapshot
from hsr_adapter.config import HSRConfig
from hsr_adapter.engines import EngineUnavailable
from hsr_adapter.expander import HSRExpander
from hsr_adapter.tools.backup_archive import archive_native_backup
from hsr_adapter.tools.restore_service import (
    _native_files,
    _native_root,
    _restore_native,
)

from app.models.task import TaskItem, TaskScriptItem


@pytest.fixture
def native_roots(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.delenv("M7A_DATA_DIR", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    m7a = tmp_path / "m7a"
    sra = tmp_path / "sra"
    sra_appdata = tmp_path / "appdata" / "SRA"
    for root in (m7a, sra, sra_appdata):
        root.mkdir(parents=True, exist_ok=True)
    return m7a, sra, sra_appdata


@pytest.mark.asyncio
@pytest.mark.parametrize(("enabled", "disabled"), [("M7A", "SRA"), ("SRA", "M7A")])
async def test_editor_archive_and_restore_skip_the_other_engine(
    native_roots, engine_services, enabled, disabled
):
    m7a, sra, sra_appdata = native_roots
    paths = {"M7A": m7a / "config.yaml", "SRA": sra_appdata / "settings.json"}
    for path in paths.values():
        path.write_bytes(b"original")
    config = HSRConfig(Info={"M7APath": m7a, "SRAPath": sra})
    ctx = RestoreContext(Config, config, str(config.uid))
    Plugin.services.unregister_owner(disabled)

    files = await _native_files(ctx)
    assert set(files.values()) == {paths[enabled]}
    backup = archive_native_backup(
        m7a,
        sra_appdata,
        include_m7a=enabled == "M7A",
        include_sra=enabled == "SRA",
    )
    assert backup.parent == await _native_root(ctx)
    for path in paths.values():
        path.write_bytes(b"changed")

    await _restore_native(ctx, backup.name)

    assert paths[enabled].read_bytes() == b"original"
    assert paths[disabled].read_bytes() == b"changed"


@pytest.mark.asyncio
@pytest.mark.parametrize("snapshot_engine", ["M7A", "SRA"])
async def test_interrupted_snapshot_uses_original_engine_set(
    native_roots, isolated_app_paths, engine_services, snapshot_engine
):
    m7a, sra, sra_appdata = native_roots
    config = HSRConfig(Info={"M7APath": m7a, "SRAPath": sra})
    await config.activate()
    task = TaskItem()
    await task.activate()
    sid = task.scripts.add(
        TaskScriptItem, payload={"info": {"script_id": str(config.uid)}}
    )
    await task.scripts.commit()
    expander = HSRExpander(task.scripts[sid], config)
    snapshot = (
        isolated_app_paths.data_path / str(config.uid) / "Temp" / "ExternalConfig"
    )

    targets = (
        (("三月七 config.yaml", m7a / "config.yaml", "M7A/config.yaml"),)
        if snapshot_engine == "M7A"
        else tuple(
            (f"SRA {name}", sra_appdata / name, f"SRA/{name}")
            for name in ("settings.json", "cache.json", "configs")
        )
    )
    files = []
    for label, target, rel in targets:
        backup = snapshot / rel
        backup.parent.mkdir(parents=True, exist_ok=True)
        existed = label in {"三月七 config.yaml", "SRA settings.json"}
        if existed:
            backup.write_bytes(b"original")
            target.write_bytes(b"interrupted")
        files.append((label, target, backup, existed))
    roots = (
        {"M7A": runtime_snapshot.path_identity(m7a), "M7A_DATA_DIR": ""}
        if snapshot_engine == "M7A"
        else {
            "SRA": runtime_snapshot.path_identity(sra),
            "SRA_APPDATA": runtime_snapshot.path_identity(sra_appdata),
        }
    )
    runtime_snapshot.save_manifest(snapshot, roots, files)
    Plugin.services.unregister_owner(snapshot_engine)

    if snapshot_engine == "M7A":
        with pytest.raises(EngineUnavailable, match="启用三月七"):
            await expander._recover_previous_snapshot()
        assert (snapshot / "snapshot.json").is_file()
        assert (m7a / "config.yaml").read_bytes() == b"interrupted"
    else:
        await expander._recover_previous_snapshot()
        assert not snapshot.exists()
        assert (sra_appdata / "settings.json").read_bytes() == b"original"
