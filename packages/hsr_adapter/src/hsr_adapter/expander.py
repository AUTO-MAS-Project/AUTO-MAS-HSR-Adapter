#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2024-2025 DLmaster361
#   Copyright © 2025-2026 AUTO-MAS Team

#   This file is part of AUTO-MAS.

#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.

#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See
#   the GNU Affero General Public License for more details.

#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.

#   Contact: DLmaster_361@163.com


import asyncio
import os
import shutil
import uuid
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from auto_mas_core import AutoProxyWorker, UiVisibility, UserExpander
from auto_mas_core.devices.task import acquire_configured_device
from auto_mas_core.host.core import Config, GameManager, History, Notify, Publisher
from auto_mas_core.host.core_script_update import (
    ScriptUpdateRequest,
    auto_recover_script_install,
    run_script_update,
)
from auto_mas_core.host.core_ws import protocol
from auto_mas_core.host.models_notification_report import (
    TaskResultData,
    TaskResultReport,
)
from auto_mas_core.host.models_schema import HistoryWrite, WSTaskNoticeData
from auto_mas_core.host.models_task import LogRecord, ScriptItem
from auto_mas_core.host.services_common_update_prefetch import prefetch_paths
from auto_mas_core.host.task_client import ClientProcess
from auto_mas_core.host.task_run_flow import begin_attempt, point
from auto_mas_core.host.utils import TASK_MODE_ZH, get_logger, is_admin
from auto_mas_core.host.utils import io as _utils_io
from auto_mas_core.host.utils_common_fluxdown_cli import FluxdownCancelUnconfirmed
from auto_mas_core.services import wait_until_settled

from hsr_adapter.config import HSRConfig, HSRUserConfig

from . import runtime_snapshot
from .AutoProxy import HSRAutoProxyTask, _server_day_clock, resolve_daily_native_modes
from .engines import (
    disable_sra_windows_notifications,
    engine_enabled,
    hold_engines,
    load_m7a_native_config,
    load_m7a_yaml,
    load_sra_native_config,
    prepare_m7a_config,
    resolve_m7a_config_path,
    resolve_sra_profile_selection,
    sra_cloud_game_enabled,
)
from .history import save_hsr_user_history
from .runtime_log import HSRRunLog
from .shared.paths import get_sra_app_data_dir
from .shared.settings import HSREngine, HSRUserControlSettings, resolve_run_engines
from .task_mapping import (
    HSR_TASK_MODULES,
    engine_label,
    engine_list,
    resolve_script_assignment,
)
from .tools.account_switch import (
    HSRAccountSwitcher,
    check_cloud_prerequisites,
    check_user_credentials,
    close_game_if_needed,
    cloud_max_queue_minutes,
    is_cloud_platform,
    is_game_management_enabled,
    merge_cloud_last_login,
    restore_game_resolution_if_needed,
    stop_external_processes,
    user_needs_account_switch,
)
from .tools.backup_archive import archive_native_backup
from .tools.cloud_browser import DEFAULT_DEBUG_PORT, is_port_free
from .tools.external_locks import (
    HSRExternalPathLockLease,
    acquire_external_path_locks,
    resolve_external_lock_paths,
    resolve_restore_lock_paths,
)
from .tools.extra_script import run_script_after_task, run_script_before_task
from .tools.managed_config import list_managed_modules
from .tools.native_control import (
    native_provider,
    resolve_plan,
    resolve_script_path,
    resolve_user_control,
)
from .tools.run_model import HSRRuntimeState
from .tools.stage_runtime import resolve_configured_daily_stages
from .tools.update import install_recovery
from .tools.update.guards import check_no_process_running

logger = get_logger("HSR 调度器")

_M7A_CONFIG_LABEL = "三月七 config.yaml"
"""外部配置备份表里三月七 config.yaml 的标签：进日志，也是原生来源前单独还原它的判据。"""


def _remove_path(path: Path) -> None:
    """删除文件或目录，供原子恢复前清理临时路径。"""

    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _restore_path_from_backup(label: str, source: Path, backup: Path) -> None:
    """用 tmp + rename 恢复一个外部配置路径。"""

    if not backup.exists():
        raise RuntimeError(f"备份路径不存在：{backup}")

    source.parent.mkdir(parents=True, exist_ok=True)

    if backup.is_dir():
        _utils_io.replace_dir(backup, source)
    else:
        host_bytes = backup.read_bytes()
        if source.is_dir():
            _remove_path(source)
        _utils_io.atomic_write(source, host_bytes)

    logger.info(f"{label} 已恢复：{source}")


class HSRExpander(UserExpander[HSRConfig]):
    """同一托管的引擎更新、原生备份和账号运行共用目录锁。"""

    def __init__(self, script_info: ScriptItem, config: HSRConfig, *, device=None):
        super().__init__(script_info, config, device=device)
        self.logs = HSRRunLog(script_info)
        self.runtime = HSRRuntimeState(log_lines=[], completion_writebacks=[])
        self._leases = AsyncExitStack()
        self.run_engines: tuple[HSREngine, ...] = ()
        self.native_controls: dict[str, HSRUserControlSettings] = {}
        self.managed_assignments: dict[str, dict[str, HSREngine]] = {}
        self.accounts = ()
        self.begin_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.temp_path = Config.data_path / self.script_info.script_id / "Temp"
        self._external_config_targets: list[tuple[str, Path, Path, bool]] = []
        self._m7a_config_prepared: bool = False
        # 同一上游 M7A/SRA 路径可能被多个 HSR 脚本共享；持有至恢复完成。
        self._external_path_lock: HSRExternalPathLockLease | None = None
        self._recovered_update_engines: set[str] = set()

    def _release_external_path_lock(self) -> None:
        lease = self._external_path_lock
        self._external_path_lock = None
        if lease is not None:
            lease.release()

    def _backup_external_config(
        self, *, label: str, source: Path, backup: Path
    ) -> None:
        """备份成功后登记恢复目标，记录原先不存在的路径以便清理。"""

        existed = source.exists()
        if existed:
            backup.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, backup, dirs_exist_ok=True)
            elif source.is_file():
                shutil.copy2(source, backup)
            else:
                raise RuntimeError(f"{label} 既不是文件也不是目录：{source}")
            logger.info(f"{label} 已备份：{source} -> {backup}")
        else:
            logger.info(f"{label} 原配置不存在，记录为缺失：{source}")
        self._external_config_targets.append((label, source, backup, existed))

    async def prepare_m7a_runtime_config(self) -> None:
        """首个实际使用三月七的账号开跑前完成迁移，并更新运行期备份的恢复目标。"""

        if self._m7a_config_prepared:
            return
        m7a_root = resolve_script_path(self.script_config, "M7A")
        if not m7a_root:
            raise RuntimeError("请先设置三月七路径")
        target = self._m7a_backup_target()
        if target is not None:
            label, source, backup, existed = target
            # 先跑纯 SRA 账号时，其前置脚本可能同时改写过旧位置的 config.yaml；
            # 触发上游迁移前先还原成启动前原件，避免把临时配置迁进 userdata。
            if existed and (
                not source.is_file() or source.read_bytes() != backup.read_bytes()
            ):
                _restore_path_from_backup(label, source, backup)
        config_path = await prepare_m7a_config(Path(m7a_root))
        if target is None:
            self._backup_external_config(
                label=_M7A_CONFIG_LABEL,
                source=config_path,
                backup=self.temp_path / "ExternalConfig" / "M7A" / "config.yaml",
            )
        else:
            label, source, backup, existed = target
            if source != config_path:
                self._external_config_targets = [
                    (label, config_path, backup, existed)
                    if item[0] == _M7A_CONFIG_LABEL
                    else item
                    for item in self._external_config_targets
                ]
        self._save_active_manifest()
        self._m7a_config_prepared = True

    def _source_roots(self, engines):
        roots = {}
        for engine in engines:
            root = resolve_script_path(self.script_config, engine)
            if root:
                roots[engine] = runtime_snapshot.path_identity(Path(root))
        if "M7A" in roots:
            roots["M7A_DATA_DIR"] = os.environ.get("M7A_DATA_DIR", "")
        if "SRA" in roots:
            roots["SRA_APPDATA"] = runtime_snapshot.path_identity(
                get_sra_app_data_dir()
            )
        return roots

    def _snapshot_files(self, engines):
        files = {}
        if "M7A" in engines:
            root = resolve_script_path(self.script_config, "M7A")
            files[_M7A_CONFIG_LABEL] = (
                resolve_m7a_config_path(root),
                "M7A/config.yaml",
            )
        if "SRA" in engines:
            appdata = get_sra_app_data_dir()
            for name in ("settings.json", "cache.json", "configs"):
                files[f"SRA {name}"] = (appdata / name, f"SRA/{name}")
        return files

    def _save_active_manifest(self):
        runtime_snapshot.save_manifest(
            self.temp_path / "ExternalConfig",
            self._source_roots(self.run_engines),
            self._external_config_targets,
            cloud=is_cloud_platform(self.script_config),
        )

    def _backup_external_configs(self):
        """先完整备份再发布就绪清单；创建期间不会触碰任何原生文件。"""
        root = self.temp_path / "ExternalConfig"
        self.temp_path.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.temp_path, prefix="hsr-backup-") as directory:
            staged = Path(directory) / "snapshot"
            staged.mkdir()
            try:
                for label, (source, relative) in self._snapshot_files(
                    self.run_engines
                ).items():
                    self._backup_external_config(
                        label=label, source=source, backup=staged / relative
                    )
                runtime_snapshot.save_manifest(
                    staged,
                    self._source_roots(self.run_engines),
                    self._external_config_targets,
                    cloud=is_cloud_platform(self.script_config),
                )
                published = [
                    (label, source, root / backup.relative_to(staged), existed)
                    for label, source, backup, existed in self._external_config_targets
                ]
                staged.rename(root)
                self._external_config_targets = published
            except BaseException:
                self._external_config_targets = []
                raise
        self._append_log("HSR 运行前原生配置已备份")

    async def _recover_previous_snapshot(self):
        root = self.temp_path / "ExternalConfig"
        if not root.exists():
            return
        document = runtime_snapshot.load_manifest(root)
        engines = tuple(
            engine for engine in ("M7A", "SRA") if engine in document["roots"]
        )
        resources = resolve_restore_lock_paths(self.script_config, engines)
        lease = await acquire_external_path_locks(resources, wait=False)
        try:
            for engine in engines:
                installation = resolve_script_path(self.script_config, engine)
                if installation and (
                    busy := await asyncio.to_thread(
                        check_no_process_running, Path(installation)
                    )
                ):
                    raise RuntimeError(
                        f"HSR 上一次备份尚待恢复，请先关闭外部脚本：{busy.reason}"
                    )
            self._external_config_targets = runtime_snapshot.verified_targets(
                root,
                document,
                self._source_roots(engines),
                self._snapshot_files(engines),
            )
            self._restore_external_config_targets()
            self._append_log("已从完整的运行期备份还原上一次中断的 HSR 原生配置")
        finally:
            lease.release()

    def _restore_external_config_targets(self) -> None:
        """运行后恢复 M7A/SRA 配置，并清理备份目录。"""

        targets = list(self._external_config_targets)
        if not targets:
            return

        errors: list[str] = []
        for label, source, backup, existed in reversed(targets):
            try:
                if not existed:
                    if source.is_dir():
                        shutil.rmtree(source)
                    elif source.exists():
                        source.unlink()
                    logger.info(f"{label} 原配置不存在，已清理任务期新增路径：{source}")
                    continue

                if (
                    backup.is_file()
                    and source.is_file()
                    and source.read_bytes() == backup.read_bytes()
                ):
                    logger.info(f"{label} 未变化，跳过恢复：{source}")
                    continue

                _restore_path_from_backup(label, source, backup)
            except Exception as e:  # noqa: BLE001
                errors.append(f"{label}: {e}")
                logger.opt(exception=True).warning(
                    f"恢复 HSR 外部配置失败：{label}: {e}"
                )

        if errors:
            raise RuntimeError("；".join(errors))
        # 退出恢复只清理已完整消费的快照；失败时保留全部原件供下次重试。
        resolved = self.temp_path / f"ExternalConfig-restored-{uuid.uuid4().hex}"
        (self.temp_path / "ExternalConfig").rename(resolved)
        try:
            shutil.rmtree(resolved)
        except OSError as exc:
            logger.warning(f"HSR 配置已还原，暂未清理备份目录 {resolved}：{exc}")
        try:
            if self.temp_path.exists() and not any(self.temp_path.iterdir()):
                self.temp_path.rmdir()
        except OSError:
            pass

        self._external_config_targets = []
        self._m7a_config_prepared = False

        logger.info("HSR 外部配置已恢复")

    async def _rollback_pending_updates(self) -> None:
        """收拾上一轮崩在中途的外部脚本更新。

        只读 journal、只动改名，不联网。放在拿到路径锁之后、备份外部配置之前：
        备份要拿到的是回滚之后的稳定状态。
        """

        from hsr_adapter.tools.update import rollback_pending

        for engine in self.run_engines:
            root = resolve_script_path(self.script_config, engine)
            if not root:
                continue
            install = Path(root)
            try:
                await rollback_pending(install, send_log=self._append_log)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - 原生事务不可凭版本号跳过
                journal = install_recovery.journal_path(install)
                if journal.is_symlink() or not journal.is_file():
                    raise
                self._append_log(
                    f"{engine_label(engine)} 原生回滚未确认，调用公共恢复入口："
                    f"{type(error).__name__}"
                )

                async def inspect():
                    return await install_recovery.inspect_installation(engine, install)

                async def reinstall():
                    await rollback_pending(install, send_log=self._append_log)
                    if journal.exists() or journal.is_symlink():
                        raise RuntimeError("原生事务仍未完成，禁止启动")

                outcome = await auto_recover_script_install(
                    ScriptUpdateRequest(str(self.script_info.script_id), "HSR", engine),
                    install_root=install,
                    inspect=inspect,
                    acknowledge=reinstall,
                    reinstall=reinstall,
                )
                if outcome not in {"reinstalled", "verified"}:
                    raise RuntimeError("未确认原生更新事务已经安全恢复")
                self._append_log(
                    f"{engine_label(engine)} 原生事务已由公共入口验证恢复：{outcome}"
                )
                self._recovered_update_engines.add(engine)

    def _update_aborted(self) -> bool:
        """用户是否已经要求停止——下载途中每收一块问一次。

        同时覆盖基类的停止标记与根任务取消状态，确保取消下载后不进入安装或
        后续账号任务。安装已开始时由安装入口等待写入结束后再交还取消。
        """

        return self.cancelled or self.task_info.info.status == "cancelled"

    @staticmethod
    async def check_prefetch(config) -> list:
        """按已启用的引擎及更新模式检查 M7A、SRA 更新需求，返回需要提前下载的发行文件列表。"""
        from auto_mas_core.host.models_schema import DownloadRequest

        from hsr_adapter.tools.update import check_engine_update

        requests = []
        if config.Update.AutoUpdateMode == "Off":
            return requests
        for engine in resolve_run_engines(config):
            root = resolve_script_path(config, engine)
            if root:
                result = await check_engine_update(
                    engine,
                    Path(root),
                    source=str(getattr(config.Update, f"{engine}Source")),
                    channel=str(config.Update.Channel or "stable"),
                    cdk=str(config.Update.MirrorChyanCDK or ""),
                    proxy=Config.proxy,
                )
                if result.candidate is not None and not result.blocked_reason:
                    candidate = result.candidate
                    requests.append(
                        DownloadRequest(
                            url=candidate.download_url,
                            content_hash=candidate.sha256 or None,
                        )
                    )
        return requests

    async def _update_external_scripts(self) -> str | None:
        """在备份配置、启动任务前更新两个外部脚本。非空返回值阻止任务启动。

        更新失败本身不算任务失败——按现有版本继续跑就是了。只有目录真的被改
        坏（回滚也失败）才必须让脚本进异常态，否则下一轮会在半坏的目录上反复
        跑。
        """

        script_config = self.script_config
        if script_config is None:
            return None
        if str(script_config.Update.AutoUpdateMode or "BeforeRun") == "Off":
            return None
        # 旧配置 AfterRun 也在此执行；任务结束后不再下载或改写安装目录。
        if self._update_aborted():
            return None

        from hsr_adapter.tools.update import update_engine_if_needed

        channel = str(script_config.Update.Channel or "stable")
        cdk = str(script_config.Update.MirrorChyanCDK or "")
        # 与 MaaFW 更新缓存同一口径：下载包落 MAS 数据目录，不落安装卷。
        download_dir = Path.cwd() / "data" / "hsr_update"

        for engine in self.run_engines:
            if self._update_aborted():
                raise asyncio.CancelledError
            if engine in getattr(self, "_recovered_update_engines", set()):
                self._append_log(f"{engine_label(engine)} 已恢复本轮不重复更新")
                continue
            root = resolve_script_path(script_config, engine)
            if not root:
                continue
            source = str(getattr(script_config.Update, f"{engine}Source") or "")
            point(self, "script_update", key=engine)
            try:
                outcome = await run_script_update(
                    ScriptUpdateRequest(str(self.script_info.script_id), "HSR", engine),
                    update_engine_if_needed,
                    engine,
                    Path(root),
                    source=source,
                    channel=channel,
                    cdk=cdk,
                    proxy=Config.proxy,
                    download_dir=download_dir,
                    send_log=self._append_log,
                    should_abort=self._update_aborted,
                )
            except asyncio.CancelledError:
                point(self, "script_update", state="cancelled", key=engine)
                raise
            except FluxdownCancelUnconfirmed:
                point(self, "script_update", state="failed", key=engine)
                raise
            except Exception as e:  # noqa: BLE001 - 未知安装状态不能沿用旧版运行
                point(self, "script_update", state="failed", key=engine)
                name = engine_label(engine, left=False)
                logger.opt(exception=True).warning(f"HSR 更新：{name}更新时出错")
                self._append_log(f"{name}更新状态无法确认，已停止任务：{e}")
                raise RuntimeError(f"{name}更新状态无法确认，不能开始任务") from e
            if outcome.blocking:
                point(self, "script_update", state="failed", key=engine)
                return outcome.message or f"{engine_label(engine)}更新未完成"
            if self._update_aborted():
                point(self, "script_update", state="cancelled", key=engine)
                raise asyncio.CancelledError
            if outcome.updated or (
                outcome.checked and not outcome.update_available and not outcome.message
            ):
                point(self, "script_update", state="succeeded", key=engine)
            elif not outcome.checked and outcome.message:
                point(self, "script_update", state="failed", key=engine)
            else:
                point(self, "script_update", state="skipped", key=engine)

        return None

    def _append_log(self, message: str) -> None:
        """向调度台日志追加一行 HSR 运行信息。"""

        self.logs.write(message)

    async def _stop_external_processes(self) -> None:
        await stop_external_processes(
            self.runtime,
            self._append_log,
            self.script_config,
            engines=self.run_engines,
        )

    async def _close_game_if_needed(self) -> None:
        """任务结束后关闭由 MAS 本次启动的游戏。"""

        if not isinstance(self.script_config, HSRConfig):
            return

        await close_game_if_needed(
            self.runtime,
            self.script_config,
            self._append_log,
            script_id=self.script_info.script_id,
        )

    async def run(self) -> None:
        # 释放账号锁之前要提交本轮已确认的完成态，包括取消/异常时路径。
        async with self._leases:
            await super().run()

    def can_run_user(self, entry) -> bool:
        return entry.Info.Status and entry.Info.RemainedDay != 0

    @asynccontextmanager
    async def _lock_accounts(self, users):
        remaining = dict.fromkeys(user.info.user_id for user in users)
        if len(remaining) != len(users) or "default" in remaining:
            raise ValueError("HSR多实例运行需要不同的真实账号")
        last_message = None
        while True:
            if self.task_info.info.status == "cancelled":
                raise asyncio.CancelledError
            async with AsyncExitStack() as locks:
                locked = []
                for user in users:
                    if user.info.user_id not in remaining:
                        continue
                    entry = self.resolve_user(user)
                    if entry is None:
                        remaining.pop(user.info.user_id)
                        await self.record_user_state(
                            user, status="异常", reason="账号配置已删除或替换"
                        )
                        continue
                    ticket = await entry.try_lock_x(cascade=True)
                    if ticket is None:
                        waiting = user
                        break
                    locks.push_async_callback(entry.unlock, ticket)
                    if self.resolve_user(user) is not entry:
                        remaining.pop(user.info.user_id)
                        await self.record_user_state(
                            user, status="异常", reason="账号配置已删除或替换"
                        )
                    elif not self.can_run_user(entry):
                        remaining.pop(user.info.user_id)
                        await self.record_user_state(
                            user, status="跳过", reason="账号已禁用或剩余天数不足"
                        )
                    else:
                        locked.append((user, entry))
                else:
                    yield tuple(locked)
                    return
            message = f"等待HSR批次账号「{waiting.info.name}」释放配置锁。"
            if message != last_message:
                await self.script_info.append_log(message + "\n")
                last_message = message
            await asyncio.sleep(1)

    async def check(self) -> str | None:
        self.accounts = await self._leases.enter_async_context(
            self._lock_accounts(tuple(self.script_info.users.values()))
        )
        script_config = self.script_config
        await self._recover_previous_snapshot()
        cloud = is_cloud_platform(script_config)
        game_management_enabled = (
            is_game_management_enabled(script_config) and not cloud
        )
        if not self.accounts:
            return "未找到任何可执行账号，请确保至少有一个启用且剩余天数不为 0 的账号"
        if cloud and not engine_enabled("M7A"):
            return "MAS 云·星穹铁道需要三月七引擎，请在插件中心启用三月七"

        candidates = resolve_run_engines(script_config)
        native_accounts = []
        managed_engines: set[HSREngine] = set()
        managed_needs_switch = False
        daily_stage_checks: list[tuple[Any, HSRUserConfig, str, HSREngine]] = []

        for user_node, user_config in self.accounts:
            uid = user_node.info.user_id
            user_name = str(user_config.Info.Name or uid)
            control = resolve_user_control(user_config, script_config=script_config)
            if control.mode == "direct":
                if cloud and "SRA" in control.engines:
                    return (
                        f"账号「{user_name}」启用了 SRA 原生模式，"
                        "云·星穹铁道不支持 SRA 原生模式，请改用三月七原生模式"
                    )
                if not control.engines:
                    return f"账号「{user_name}」没有可用的原生引擎，请检查引擎启用状态和脚本路径"
                for engine in control.engines:
                    label = engine_label(engine)
                    if not engine_enabled(engine):
                        return f"账号「{user_name}」所选的{label}原生引擎未启用或不可用"
                    if engine not in candidates:
                        return f"账号「{user_name}」未配置{label}原生脚本路径"
                native_accounts.append((user_name, control))
                self.native_controls[uid] = control
                continue

            plan = resolve_plan(user_config, script_config)
            assert plan is not None
            assignments: dict[str, HSREngine] = {}
            for module in HSR_TASK_MODULES:
                if not getattr(plan.TaskSwitch, module.key):
                    continue
                assigned = resolve_script_assignment(
                    module,
                    script_config,
                    user_config=plan,
                    effective_engines=candidates,
                )
                if assigned not in candidates:
                    label = engine_label(assigned)
                    return (
                        f"账号「{user_name}」模块「{module.name}」需要{label}，"
                        "请检查引擎启用状态和脚本路径"
                    )
                assignments[module.key] = assigned
                if module.key == "Daily":
                    daily_stage_checks.append((plan, user_config, user_name, assigned))
            self.managed_assignments[uid] = assignments
            if assignments:
                managed_engines.update(assignments.values())
                managed_needs_switch |= user_needs_account_switch(user_config)

        # SRA StartGame can be needed even when every managed module runs on M7A.
        sra_login = bool(managed_engines and "SRA" in candidates)
        needed = managed_engines | {
            engine for _, control in native_accounts for engine in control.engines
        }
        if sra_login:
            needed.add("SRA")
        self.run_engines = tuple(engine for engine in candidates if engine in needed)
        self._leases.enter_context(hold_engines(script_config, self.run_engines))

        if cloud:
            cloud_error = self._check_cloud_prerequisites(script_config)
            if cloud_error:
                return cloud_error

        for engine in self.run_engines:
            name = "SRA-cli.exe" if engine == "SRA" else "March7th Assistant.exe"
            executable = Path(resolve_script_path(script_config, engine)) / name
            if not executable.is_file():
                label = engine_label(engine, left=False)
                return f"{label}路径中未找到 {name}：{executable}"

        m7a_native_cloud_warned = False
        for user_name, control in native_accounts:
            for engine in control.engines:
                label = engine_label(engine, left=False)
                native_config = native_provider(engine).native_config_path(
                    script_config
                )
                if not native_config.is_file():
                    return (
                        f"账号「{user_name}」{label}原生配置不存在：{native_config}，"
                        f"请先在{engine_label(engine)}中保存一次设置"
                    )
            if not cloud and "M7A" in control.engines and not m7a_native_cloud_warned:
                m7a_native_cloud_warned = self._warn_m7a_native_cloud_game(
                    script_config
                )
            if cloud:
                port = self._m7a_direct_debug_port(script_config)
                if not is_port_free(port):
                    return (
                        f"账号「{user_name}」三月七原生模式不可用：三月七配置的浏览器"
                        f"调试端口 {port} 已被占用，请在三月七设置中修改"
                    )

        # 后端未提权时：MAS 起游戏会 WinError 740，直接拦下；不管游戏时只提示，
        # SRA 带 --no-admin 原地继续，三月七会另起提权进程并被判为失败。
        # 云平台不起本地客户端，只提示。
        if not is_admin():
            if game_management_enabled:
                return (
                    "AUTO-MAS 未以管理员身份运行，无法由 MAS 启动游戏；"
                    "请以管理员身份运行 AUTO-MAS，或在脚本设置中关闭「MAS 管理游戏」"
                )
            logger.warning("AUTO-MAS 未以管理员身份运行，HSR 外部脚本可能无法正常执行")
            self._append_log(
                "AUTO-MAS 未以管理员身份运行：SRA 将以非管理员身份继续，"
                "三月七会另起提权进程、脱离 MAS 跟踪并被判为失败；"
                "建议以管理员身份运行 AUTO-MAS"
            )

        try:
            if "M7A" in managed_engines:
                load_m7a_native_config(script_config)
            if "SRA" in managed_engines:
                # 脚本配置的档案不存在时 resolve 会静默回退；运行日志里要说清。
                profile = resolve_sra_profile_selection(script_config)
                if profile.fallback and profile.fallback_reason:
                    self._append_log(profile.fallback_reason)
                load_sra_native_config(script_config)
        except (FileNotFoundError, OSError, ValueError) as exc:
            return f"HSR 原生配置不可用：{exc}"

        # 以下两条只提示不阻断：MAS 不按次改写 SRA 的云游戏开关，也不接管三月七
        # 自己保存的账号。
        if "SRA" in self.run_engines and sra_cloud_game_enabled():
            self._append_log(
                "SRA 设置中开启了云游戏，SRA 任务将运行云·星穹铁道而不是本地客户端；"
                "如需本地运行，请在 SRA 设置中关闭云游戏"
            )
        if (
            not cloud
            and sra_login
            and "M7A" in self.run_engines
            and managed_needs_switch
        ):
            m7a_path = resolve_script_path(script_config, "M7A")
            accounts_dir = Path(m7a_path) / "settings" / "accounts"
            try:
                has_m7a_accounts = accounts_dir.is_dir() and any(accounts_dir.iterdir())
            except OSError:
                has_m7a_accounts = False
            if has_m7a_accounts:
                self._append_log(
                    "三月七内置账号管理与 MAS 切号可能互相覆盖，建议二选一"
                    f"（三月七已保存账号：{accounts_dir}）"
                )

        # shared 来源账号共用一份计划，同一条「未选择副本」提示只记一次。
        precheck_seen: set[str] = set()
        for plan, user_config, user_name, assigned in daily_stage_checks:
            self._precheck_daily_stages(
                script_config,
                plan,
                user_config,
                user_name,
                assigned,
                seen=precheck_seen,
            )

        if sra_login:
            return self._validate_sra_user_credentials()

        return None

    @staticmethod
    def _check_cloud_prerequisites(script_config: HSRConfig) -> str:
        """云·星穹铁道的托管级前置；通过返回空串。"""

        return check_cloud_prerequisites(script_config)

    def _warn_m7a_native_cloud_game(self, script_config: HSRConfig) -> bool:
        """客户端平台 + 三月七原生来源，而三月七自己开了云游戏：只提示，不报错。

        原生来源不钉云开关、尊重三月七的配置，这是上游一直支持的用法；这里建议改用
        云·星穹铁道平台，由 MAS 托管浏览器并按账号隔离登录。返回是否提示过。
        """

        try:
            value = load_m7a_native_config(script_config).get("cloud_game_enable")
        except (FileNotFoundError, OSError, ValueError):
            return False
        if not (value is True or str(value).strip().lower() in ("true", "1")):
            return False
        message = (
            "三月七设置里开了云游戏，本轮按三月七自己的云模式运行；"
            "建议把游戏平台改为云·星穹铁道，由 MAS 托管浏览器并按账号隔离登录"
            "（首次需重新登录一次）"
        )
        if is_game_management_enabled(script_config):
            message += "。MAS 仍会启动游戏客户端，建议关闭 MAS 管理游戏"
        self._append_log(message)
        return True

    @staticmethod
    def _m7a_direct_debug_port(script_config: HSRConfig) -> int:
        """原生来源读三月七自己配置的浏览器调试端口（缺省 9222），MAS 不改它。"""

        try:
            value = load_m7a_native_config(script_config).get("browser_debug_port")
            return int(value) if value else DEFAULT_DEBUG_PORT
        except (FileNotFoundError, OSError, ValueError, TypeError):
            return DEFAULT_DEBUG_PORT

    def _precheck_daily_stages(
        self,
        script_config: HSRConfig,
        plan: Any,
        user_config: HSRUserConfig,
        user_name: str,
        assigned: str,
        *,
        seen: set[str] | None = None,
    ) -> None:
        """把体力模块「引擎名下没配关卡」的跳过判定提前到预检，只提示不阻断。

        口径与 ``HSRAutoProxyTask._resolve_daily_runnable_parts`` 完全一致：
        SRA 开了「使用培养目标」或活动双倍、M7A 开了培养目标或任一活动时，副本由
        脚本自己决定，缺主关卡是正常的，不提示。

        这里刻意只写日志、不返回错误：``TaskSwitch.Daily`` 默认开启，新建账号在配
        好副本之前天然处于「该引擎下一个关卡都没选」的状态，若据此中止整个任务，
        一个还没配完的用户会连带让同托管下其他账号全部跑不了。用户在编辑页已经
        能看到「当前引擎下未选择副本」的提示，这里再在开跑前复述一次即可。

        副本、托管值与历战余响开始日读 ``plan``，本周是否已完成读 ``user_config``。
        脚本来源账号共用一份计划，提示以「共享任务配置」为主语、经 ``seen``
        去重，免得 N 个账号把同一句话刷 N 遍。
        """

        engine_name = engine_label(assigned)
        subject = "共享任务配置：" if plan is script_config else f"账号「{user_name}」"

        def log_once(message: str) -> None:
            if seen is not None:
                if message in seen:
                    return
                seen.add(message)
            self._append_log(message)

        try:
            values: dict[str, object] = {}
            for module in list_managed_modules(assigned, script_config, plan):
                if module.key == "Daily":
                    values = {field.key: field.value for field in module.fields}
                    break
        except (OSError, ValueError, TypeError):
            values = {}
        cultivation_enabled, activity_enabled = resolve_daily_native_modes(
            assigned, values
        )
        main_configured, eow_configured = resolve_configured_daily_stages(
            plan, assigned
        )
        if cultivation_enabled or activity_enabled:
            main_configured = True
        daily_eow_enabled, _ = HSRAutoProxyTask._resolve_daily_params(
            user_config, plan=plan
        )

        if not main_configured and not eow_configured:
            log_once(
                f"{subject}体力模块由{engine_name}执行，"
                f"但{engine_name}下未选择体力副本和历战余响关卡，体力模块本轮不会执行。"
                "副本按执行引擎分别保存，切换引擎后需要重新选择；"
                "或在该引擎中开启「培养目标」由脚本自行决定副本"
            )
            return
        if not main_configured and not daily_eow_enabled:
            log_once(
                f"{subject}{engine_label(assigned, left=False)}下未选择体力副本，"
                "今日不需要历战余响，体力模块将跳过"
            )
        if daily_eow_enabled and not eow_configured:
            log_once(
                f"{subject}本周需要历战余响，但{engine_name}下未选择"
                "历战余响关卡，历战余响将跳过"
            )

    def _proxy_times_limit_reached(self, user_config) -> bool:
        """今日代理次数是否已达托管页设定的上限（0 = 不限）。

        ``Data.ProxyTimes`` 按服务器日期累计，写回逻辑换日时会重新从 1 起算，
        所以这里只在 ``LastProxyDate`` 是今天时才算数。
        """

        assert self.script_config is not None
        limit = int(self.script_config.Run.ProxyTimesLimit or 0)
        if limit == 0:
            return False
        today = _server_day_clock().strftime("%Y-%m-%d")
        if str(user_config.Data.LastProxyDate.strftime("%Y-%m-%d") or "") != today:
            return False
        return int(user_config.Data.ProxyTimes or 0) >= limit

    def _validate_sra_user_credentials(self) -> str | None:
        """校验启用账号的 SRA 登录/切号凭证。"""

        for user, user_config in self.accounts:
            if not self.managed_assignments.get(user.info.user_id):
                continue
            user_name = user_config.Info.Name
            result = check_user_credentials(user_config, user_name)
            if result != "Pass":
                return result

        return None

    async def _apply_completion_writebacks(self) -> None:
        """持有 X 锁时，把真实成功的完成态写入账号 Data。"""

        pending = list(self.runtime.completion_writebacks)
        if not pending:
            return

        script_config = self.script_config
        for item in pending:
            user_uuid = uuid.UUID(item.user_id)
            user_config = script_config.UserData[user_uuid]
            for group, key, value in item.fields:
                setattr(getattr(user_config, group), key, value)
            await user_config.commit()
            logger.success(f"账号「{item.user_name}」HSR 完成态已写回：{item.reason}")

        self.runtime.completion_writebacks.clear()

    async def _apply_cloud_login_writebacks(self) -> None:
        """持有 X 锁时把本轮确认已登录的时间合并进 ``Cloud.LastLogin``。

        只是给界面看的记录，写失败只记日志，不影响任务结果。
        """

        pending = dict(self.runtime.cloud_login_times)
        if not pending:
            return
        try:
            await merge_cloud_last_login(self.script_config, pending)
        except Exception as e:  # noqa: BLE001
            logger.opt(exception=True).warning(f"云·星穹铁道登录时间写回失败：{e}")
            self._append_log(f"云·星穹铁道登录时间写回失败：{e}")
            return
        self.runtime.cloud_login_times.clear()
        logger.info(f"云·星穹铁道登录时间已写回：{sorted(pending)}")

    async def prepare(self):
        """锁定配置并完成外部脚本的任务前准备。"""

        if not self.run_engines:
            return
        try:
            external_paths = resolve_external_lock_paths(
                self.script_config,
                self.run_engines,
            )
            self._external_path_lock = await acquire_external_path_locks(
                external_paths,
                wait=False,
            )
            self._append_log("HSR 外部脚本目录运行锁已获取")

            await self._rollback_pending_updates()
            paths = self.script_info.info.params.get("prefetch_paths", {})
            token = prefetch_paths.set(paths)
            try:
                update_error = await self._update_external_scripts()
            finally:
                prefetch_paths.reset(token)
            if update_error:
                raise RuntimeError(update_error)
            m7a_root = resolve_script_path(self.script_config, "M7A")
            self._backup_external_configs()
            # 运行前归档两引擎原生配置到持久池（运行会写托管字段、结束按运行期
            # 备份清单还原，崩溃残留会污染；持久归档提供跨会话找回。指纹去重，
            # 失败不阻断任务）
            try:
                archive_native_backup(
                    Path(m7a_root) if m7a_root else None,
                    get_sra_app_data_dir(),
                    include_m7a="M7A" in self.run_engines,
                    include_sra="SRA" in self.run_engines,
                )
            except Exception:
                logger.opt(exception=True).warning(
                    "HSR 运行前原生配置归档失败，已跳过（不阻断任务）"
                )
            if "SRA" in self.run_engines:
                try:
                    disable_sra_windows_notifications()
                    self._append_log("已确认 SRA 本体 Windows 系统通知在本轮为关闭状态")
                except Exception as e:  # noqa: BLE001
                    logger.warning(f"SRA 本体 Windows 通知关闭失败：{e}")
                    self._append_log(f"SRA 本体 Windows 通知关闭失败，将继续执行：{e}")
        except BaseException:
            # 若备份已登记目标，交给 final_task 在恢复后释放；否则没有
            # 关键区需要收尾，可以立即释放空/已获取的 lease。
            if not self._external_config_targets:
                self._release_external_path_lock()
            raise

    def build_worker(self, user, config, *, device=None):
        if user.info.user_id in self.native_controls:
            return HSRNativeWorker(self, user, config, device=device)
        return HSRAutoProxyTask(self, user, config, device=device)

    async def dispatch_users(self, users):
        for user, config in self.accounts:
            if self._update_aborted():
                raise asyncio.CancelledError
            if (
                user.info.user_id in self.managed_assignments
                and self.task_info.is_queue_task
                and self._proxy_times_limit_reached(config)
            ):
                await self.record_user_state(
                    user, status="跳过", reason="今日代理次数已达上限，跳过"
                )
                continue
            try:
                ticket = None
                try:
                    if config._ui_visibility("game", "game_id") == UiVisibility.HIDE:
                        device = None
                    elif config.game.game_id == "@parent":
                        device = self.device
                    else:
                        ticket, device = await acquire_configured_device(
                            config,
                            subscriber_id=self.task_info.uid,
                            usage=f"{self.script_info.info.name} / {user.info.name}",
                        )
                except Exception as error:
                    await self.record_user_state(user, status="异常", reason=str(error))
                    try:
                        await History.record(
                            HistoryWrite(
                                time=datetime.now().astimezone(),
                                username=user.info.name,
                                script_name=self.script_info.info.name,
                                status="error",
                                message=f"账号游戏资源准备失败，未进入 HSR 执行：{error}",
                                logs=self.script_info.current.log + str(error),
                            )
                        )
                    except Exception as failure:
                        logger.warning(f"资源准备失败历史保存失败：{failure}")
                    continue
                if self.runtime.device is not device:
                    await self._close_game_if_needed()
                    self.runtime.game_started_by_mas = False
                    self.runtime.game_launch_checked = False
                self.runtime.game_process_manager = ClientProcess(device=device)
                self.runtime.device = device
                try:
                    await self.spawn(self.build_worker(user, config, device=device))
                finally:
                    if ticket is not None:
                        await self._close_game_if_needed()
                        self.runtime.game_started_by_mas = False
            finally:
                if ticket is not None:
                    await wait_until_settled(
                        asyncio.create_task(GameManager.unsubscribe(ticket))
                    )
                if ticket is not None:
                    self.runtime.device = None
                    self.runtime.game_process_manager = ClientProcess(device=None)

    def _reset_m7a_config_for_direct(self, user_name: str) -> None:
        """原生来源前把三月七 config.yaml 还原成本轮开始前的原样。

        托管三月七模块把 MAS 模板字段（副本、奖励开关、关通知、云平台端口等）
        直接写进真实 config.yaml，整轮结束才按运行期备份还原；三月七自己也会
        把运行状态（各任务时间戳等）写回同一个文件。同一轮里排在别的用户之后的
        原生来源账号不还原，跑的就是上一个账号留下的配置，而不是「原样跑原生配置」。
        备份在 ``prepare`` 里取（不触发迁移），迁移在首个使用三月七的账号开跑前执行并更新恢复路径，还原不动备份，收尾照常再还原一次。
        """

        for label, source, backup, existed in self._external_config_targets:
            if label != _M7A_CONFIG_LABEL or not existed:
                continue
            try:
                _restore_path_from_backup(label, source, backup)
            except Exception as e:  # noqa: BLE001
                logger.opt(exception=True).warning(f"原生来源前还原三月七配置失败：{e}")
                self._append_log(
                    f"账号「{user_name}」原生来源前还原三月七 config.yaml 失败，"
                    f"将按当前文件运行：{e}"
                )
                return
            self._append_log(
                f"账号「{user_name}」原生来源前已把三月七 config.yaml 还原为本轮开始前的原生配置"
            )
            return

    def reset_managed_baseline(self, user_name: str) -> None:
        """托管账号开跑前把三月七 config.yaml 还原成本轮运行期备份。

        托管模块的 patch 直接写进真实 config.yaml，而下一个托管账号没在 MAS 里
        覆盖的字段、活动子开关等「原生值」又从这份文件读——不还原就会继承上一个
        用户的覆盖值。文件已与备份一致（本轮第一个账号、上一个账号没跑三月七）时
        不动它。必须在任务前脚本之前（它在托管队列里跑），按账号换整份配置的
        任务前脚本才不会被这里盖掉。还原失败只记日志，按当前文件继续。
        """

        target = self._m7a_backup_target()
        if target is None:
            return
        label, source, backup, existed = target
        if not existed:
            return
        try:
            if source.read_bytes() == backup.read_bytes():
                return
            _restore_path_from_backup(label, source, backup)
        except Exception as e:  # noqa: BLE001
            logger.opt(exception=True).warning(f"托管账号开跑前还原三月七配置失败：{e}")
            self._append_log(
                f"账号「{user_name}」开跑前还原三月七 config.yaml 失败，"
                f"将在当前文件上继续：{e}"
            )
            return
        logger.info(f"账号「{user_name}」开跑前已把{label}还原为本轮运行期备份")

    def _m7a_backup_target(self) -> tuple[str, Path, Path, bool] | None:
        """外部配置备份表里三月七 config.yaml 那一项；本轮没备份它时为 None。"""

        for target in self._external_config_targets:
            if target[0] == _M7A_CONFIG_LABEL:
                return target
        return None

    def _read_m7a_config_bytes(self) -> bytes | None:
        """原生来源开跑前三月七 config.yaml 的原始字节，读不到时为 None。"""

        target = self._m7a_backup_target()
        if target is None:
            return None
        try:
            return target[1].read_bytes()
        except OSError:
            return None

    def _refresh_m7a_backup_after_direct(
        self, user_name: str, before_run: bytes | None
    ) -> None:
        """原生来源三月七跑完后，把本轮 config.yaml 的运行期备份刷新为当前文件。

        原生来源前 :meth:`_reset_m7a_config_for_direct` 已把文件还原成本轮开始前的原生
        配置，跑完的文件就是「原生配置 + 三月七自己写回的状态」（周常时间戳、
        体力计划余量、每日实训记录等）。``final_task`` / ``on_crash`` 按备份整轮还原，
        不刷新的话这些状态每轮都被抹掉，原生来源账号的周常每轮重进。同一轮后面的托管
        用户仍在刷新后的文件上打 patch，整轮结束还原回刷新后的备份；后面的原生来源账号
        原生来源前也还原成它。

        只在开跑前的文件与备份逐字节一致时刷新：不一致说明任务前脚本改过它（按账号
        切换整份配置的用法）或原生来源前还原失败，这时跑完的文件不是「原生 + 三月七状态」，
        保持原先的整轮还原语义。刷新失败只记日志，不影响后续账号与收尾。
        """

        target = self._m7a_backup_target()
        if target is None:
            return
        label, source, backup, existed = target
        if not existed:
            return
        try:
            if before_run is None or before_run != backup.read_bytes():
                self._append_log(
                    f"账号「{user_name}」原生来源前三月七 config.yaml 与本轮开始前的原生配置"
                    "不一致（任务前脚本改过或原生来源前还原失败），不刷新运行期备份，"
                    "整轮结束仍按本轮开始前的配置还原"
                )
                return
            current = source.read_bytes()
            # 三月七写配置不是原子写，超时被强杀可能留下截断的文件；只有能解析成
            # 非空对象才当新备份，否则维持整轮还原，把损坏的文件修回去。
            try:
                parsed = load_m7a_yaml(current.decode("utf-8-sig"))
            except Exception:  # noqa: BLE001
                parsed = None
            if not isinstance(parsed, dict) or not parsed:
                self._append_log(
                    f"账号「{user_name}」原生来源后三月七 config.yaml 不是有效配置，"
                    "不刷新运行期备份，整轮结束按本轮开始前的配置还原"
                )
                return
            refreshed = runtime_snapshot.store_native_file(backup.parent, current)
            updated = [
                (name, target, refreshed if name == label else saved, present)
                for name, target, saved, present in self._external_config_targets
            ]
            runtime_snapshot.save_manifest(
                self.temp_path / "ExternalConfig",
                self._source_roots(self.run_engines),
                updated,
                cloud=is_cloud_platform(self.script_config),
            )
            self._external_config_targets = updated
        except Exception as e:  # noqa: BLE001
            logger.opt(exception=True).warning(
                f"原生来源后刷新{label}运行期备份失败：{e}"
            )
            self._append_log(
                f"账号「{user_name}」原生来源后刷新三月七 config.yaml 备份失败，"
                f"整轮结束将按本轮开始前的配置还原：{e}"
            )
            return
        logger.info(f"{label} 运行期备份已刷新为原生来源后的文件：{source} -> {backup}")
        self._append_log(
            f"账号「{user_name}」原生来源结束，三月七 config.yaml 的运行期备份已刷新，"
            "整轮结束保留三月七自己写回的运行状态"
        )

    def _log_ignored_m7a_after_finish(self) -> None:
        """原生来源下三月七的 ``after_finish`` 被运行环境钉成 None，配了别的值就说一声。"""

        try:
            after_finish = load_m7a_native_config(self.script_config).get(
                "after_finish"
            )
        except (FileNotFoundError, OSError, ValueError):
            return
        if after_finish is None or str(after_finish) == "None":
            return
        self._append_log(
            f"本轮忽略三月七的收尾动作（{after_finish}），"
            "关机/睡眠请用 MAS 的队列完成后操作"
        )

    async def _restore_external_configs(self) -> str:
        """恢复 SRA / M7A 外部配置，返回错误文本或空串。"""

        if not self._external_config_targets:
            return ""

        try:
            self._restore_external_config_targets()
            self._append_log("HSR 外部脚本配置已恢复")
            return ""
        except Exception as e:  # noqa: BLE001
            logger.opt(exception=True).warning(f"HSR 外部脚本配置恢复失败：{e}")
            self._append_log(f"HSR 外部脚本配置恢复失败：{e}")
            return f"HSR 外部脚本配置恢复失败：{e}"

    async def _push_result_notification(self) -> None:
        """推送 HSR 托管级任务结果。"""

        if not self.script_info.user_list:
            return

        over_count = sum(1 for u in self.script_info.user_list if u.status == "完成")
        # 「跳过」不算未完成，与公共口径 UserRunSummary.uncompleted_count（只算
        # 异常 + 等待）一致；否则被上限挡住的用户会把报告标题变成「存在异常」，
        # 「仅失败时」也会照推。
        uncompleted_count = sum(
            1 for u in self.script_info.user_list if u.status not in ("完成", "跳过")
        )
        task_mode = TASK_MODE_ZH.get(self.task_info.mode, self.task_info.mode)
        title = (
            f"{datetime.now().strftime('%m-%d')} | "
            f"{self.script_info.name or '空白'}的{task_mode}任务报告"
        )
        result: TaskResultData = {
            "title": f"{task_mode}任务报告",
            "script_name": self.script_info.name or "空白",
            "start_time": self.begin_time,
            "end_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "completed_count": over_count,
            "uncompleted_count": uncompleted_count,
            "result": self.script_info.result,
        }

        try:
            await Notify.push_proxy_result(
                title=title,
                report=TaskResultReport.from_message(result),
                task_info=self.task_info,
            )
        except Exception as e:  # noqa: BLE001
            logger.opt(exception=True).warning(f"推送 HSR 代理结果时出现异常: {e}")
            await self._send_notification_error(f"推送 HSR 代理结果时出现异常: {e}")

    async def _send_notification_error(self, message: str) -> None:
        """通知失败时尽量提示前端；提示失败不影响任务收尾。"""

        try:
            await Publisher.send(
                id=self.task_info.task_id,
                type=protocol.TASK_NOTICE,
                data=WSTaskNoticeData(level="error", message=message),
            )
        except Exception as e:  # noqa: BLE001
            logger.warning(f"发送 HSR 通知错误提示失败：{e}")

    async def finish(self):
        """还原游戏与脚本目录，并在仍持有账号锁时登记已完成项。"""
        if self._external_path_lock is None:
            await self.logs.flush()
            return
        final_errors: list[str] = []
        try:
            await self._stop_external_processes()
        except Exception as e:  # noqa: BLE001
            msg = f"停止 SRA / 三月七外部进程失败：{e}"
            logger.opt(exception=True).warning(msg)
            self._append_log(msg)
            final_errors.append(msg)

        try:
            await self._close_game_if_needed()
        except Exception as e:  # noqa: BLE001
            msg = f"关闭 HSR 游戏进程失败：{e}"
            logger.opt(exception=True).warning(msg)
            self._append_log(msg)
            final_errors.append(msg)

        try:
            # 关闭游戏后、释放目录锁前恢复分辨率。
            if (
                isinstance(self.script_config, HSRConfig)
                and is_game_management_enabled(self.script_config)
                and not is_cloud_platform(self.script_config)
            ):
                restore_game_resolution_if_needed(
                    self.runtime,
                    self._append_log,
                )
        except Exception as e:  # noqa: BLE001
            msg = f"恢复星铁分辨率注册表失败：{e}"
            logger.opt(exception=True).warning(msg)
            self._append_log(msg)
            final_errors.append(msg)

        try:
            restore_error = await self._restore_external_configs()
        finally:
            # 备份/运行/恢复是同一关键区；配置解锁与通知在锁释放后进行。
            self._release_external_path_lock()
        if restore_error:
            final_errors.append(restore_error)

        try:
            await self._apply_completion_writebacks()
        except Exception as error:
            final_errors.append(f"HSR 已完成模块状态写回失败：{error}")
        await self._apply_cloud_login_writebacks()
        if final_errors:
            await self.script_info.set_state(status="异常")
        await self.logs.flush()
        await self._push_result_notification()
        if final_errors:
            raise RuntimeError("；".join(final_errors))

    async def on_crash(self, e: Exception):
        """任务异常处理"""

        await self.script_info.set_state(status="异常")
        logger.opt(exception=True).warning(f"HSR 任务出现异常：{e}")
        self._append_log(f"HSR 任务出现异常：{e}")
        await self.logs.flush()
        await Publisher.send(
            id=self.task_info.task_id,
            type=protocol.TASK_NOTICE,
            data=WSTaskNoticeData(level="error", message=f"HSR 任务出现异常：{e}"),
        )


class HSRNativeWorker(AutoProxyWorker):
    """在账号锁内运行选择的原生档案；用户脚本和历史在取消保护区收尾。"""

    mark_user_cancelled = False

    def __init__(self, expander, user, config, *, device=None):
        super().__init__(expander, user, config, device=device)
        self.script_config = expander.script_config
        self.hooks_started = False
        self.log_record = None

    async def main_logic(self):
        user_item, user_config = self.user_info, self.user_config
        control = self.expander.native_controls[user_item.info.user_id]
        user_name = str(user_config.Info.Name or user_item.name)
        started_at = datetime.now().astimezone()
        log_item = LogRecord(status="HSR 脚本原生来源运行中")
        log_item = await user_item.add_log_record(started_at, log_item)
        await user_item.set_state(status="运行")
        self.log_record = log_item

        try:
            begin_attempt(self, 1)
            if "M7A" in control.engines:
                await self.expander.prepare_m7a_runtime_config()
                # 端口（云平台）与收尾动作都要从还原后的原生配置里读，先还原再往下走；
                # 必须在任务前脚本之前：原生来源多账号共用一份 config.yaml，按账号改它的
                # 正是任务前脚本，还原放后面会把它的改动整份盖掉。
                self.expander._reset_m7a_config_for_direct(user_name)

            # 执行任务前脚本（每账号仅一次）
            self.hooks_started = True
            await run_script_before_task(user_config)

            switcher = HSRAccountSwitcher(
                script_config=self.script_config,
                runtime=self.expander.runtime,
                append_log=self._append_log,
                script_id=self.script_info.script_id,
                user_id=user_item.user_id,
            )
            self.expander.runtime.game_launch_checked = False
            cloud = is_cloud_platform(self.script_config)
            if cloud:
                # 原生来源 + 云：MAS 照样托管本账号的浏览器，但端口用三月七自己配置的
                # browser_debug_port（原生来源不写账号配置）。
                await switcher.ensure_cloud_browser(
                    fixed_port=self.expander._m7a_direct_debug_port(self.script_config)
                )
            else:
                await switcher.ensure_game_started_by_mas()
            if cloud:
                self._append_log(
                    f"账号「{user_name}」进入脚本原生来源；MAS 托管该账号的云浏览器，"
                    f"三月七按原生配置连接并执行：{engine_list(control.engines)}"
                )
            elif is_game_management_enabled(self.script_config):
                self._append_log(
                    f"账号「{user_name}」进入脚本原生来源；MAS 负责先启动游戏并跟踪脚本进程，"
                    f"原生配置原样执行：{engine_list(control.engines)}"
                )
            else:
                self._append_log(
                    f"账号「{user_name}」进入脚本原生来源；MAS 不管理游戏，"
                    f"仅运行原生配置并跟踪脚本进程：{engine_list(control.engines)}"
                )
            timeout_seconds = control.timeout_seconds
            if cloud:
                # 云·星穹铁道整轮只排一次队，原生来源加一份排队预算。
                queue_minutes = cloud_max_queue_minutes(self.script_config)
                timeout_seconds += queue_minutes * 60
                self._append_log(
                    f"原生来源按整份原生配置一次跑完，单个脚本运行上限 "
                    f"{control.timeout_minutes + queue_minutes} 分钟"
                    f"（日常 {control.daily_limit_minutes} + 周常 "
                    f"{control.weekly_limit_minutes} + 云排队 {queue_minutes}），"
                    "超时将终止脚本进程"
                )
            else:
                self._append_log(
                    f"原生来源按整份原生配置一次跑完，单个脚本运行上限 {control.timeout_minutes} 分钟"
                    f"（日常 {control.daily_limit_minutes} + 周常 {control.weekly_limit_minutes}），"
                    "超时将终止脚本进程"
                )
            if "M7A" in control.engines:
                self.expander._log_ignored_m7a_after_finish()

            try:
                for engine in control.engines:
                    # 复用旧脚本切号的等待/切换语义。
                    await switcher.wait_before_external_script(engine, user_name)
                    provider = native_provider(engine)
                    session = await provider.open_direct_session(
                        script_config=self.script_config,
                        log=self._append_log,
                    )
                    try:
                        m7a_before_run = (
                            self.expander._read_m7a_config_bytes()
                            if engine == "M7A"
                            else None
                        )
                        point(self, "run", key=engine)
                        try:
                            result = await session.run(timeout_seconds)
                        except asyncio.CancelledError:
                            point(self, "run", state="cancelled", key=engine)
                            raise
                        except Exception:
                            point(self, "run", state="failed", key=engine)
                            raise
                        point(
                            self,
                            "run",
                            state="succeeded" if result.success else "failed",
                            key=engine,
                        )
                        if engine == "M7A":
                            # 成败都刷新：跑失败时三月七已经写回的状态同样是真实状态。
                            self.expander._refresh_m7a_backup_after_direct(
                                user_name, m7a_before_run
                            )
                        if not result.success:
                            raise RuntimeError(
                                result.error
                                or f"{engine_label(engine, left=False)}原生来源执行失败"
                            )
                        summary = (
                            result.summary
                            or f"{engine_label(engine, left=False)}原生来源执行完成"
                        )
                        self._append_log(f"账号「{user_name}」{summary}")
                    except asyncio.CancelledError:
                        await session.cancel()
                        raise
                    finally:
                        await session.close()
            except Exception:
                await user_item.set_state(status="异常")
                await log_item.set_state(status="HSR 脚本原生来源异常")
                raise

            await user_item.set_state(status="完成")
            await log_item.set_state(status="HSR 脚本原生来源完成")
            return
        except asyncio.CancelledError:
            await user_item.set_state(status="异常")
            await log_item.set_state(status="任务被用户手动中止")
            raise
        except Exception as error:
            await user_item.set_state(status="异常")
            await log_item.set_state(status=f"HSR 脚本原生来源异常: {error}")
            raise

    def _append_log(self, message):
        self.expander.logs.write(message, self.log_record)

    async def finish(self):
        user = self.user_info
        try:
            self.expander.history.begin_user_history_capture(
                self.script_info,
                user,
                failed=user.status == "异常" and not self.cancelled,
            )
            if self.hooks_started:
                await run_script_after_task(self.user_config)
        except Exception as error:
            await user.set_state(status="异常")
            if self.log_record is not None:
                await self.log_record.set_state(status=f"HSR 任务后脚本失败: {error}")
                await self.log_record.append_content(str(error) + "\n")
            raise
        finally:
            await self.expander.logs.flush()
            await save_hsr_user_history(
                history=self.expander.history,
                script_info=self.script_info,
                user_item=user,
                cancelled=self.cancelled,
            )

    async def on_crash(self, error):
        await self.user_info.set_state(status="异常")
        self._append_log(f"HSR 原生账号执行异常：{error}")
