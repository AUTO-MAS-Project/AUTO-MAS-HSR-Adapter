"""HSR 配置保持内置专项字段、集合身份及 SDK 投影。"""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path as NativePath
from typing import Annotated, ClassVar, Literal

from auto_mas_core import (
    AccountGameBinding,
    GameBinding,
    ScriptEntry,
    UserEntry,
)
from auto_mas_core.host.config import (
    ConfigCollection,
    ConfigGroup,
    DeclarativeBlock,
    ExportContext,
    HostBlock,
    NodeState,
    PluginBlock,
    UiVisibility,
    Virtual,
    collection,
    encrypted,
    legacy,
    tz,
    ui,
    virtual_field,
)
from auto_mas_core.host.config_types import (
    STANDARD_BLOCKED_DIRS,
    FolderPath,
    JsonDictString,
    path_policy,
)
from auto_mas_core.host.models_config_shared import (
    AccountCredentialFields,
    AccountNameFields,
    AccountRunFields,
    AccountRunStatusFields,
    AccountScriptHookFields,
    SRAProfileName,
    _tag_notes,
    _tag_proxy,
    _tag_remained_days,
    none_as,
)
from auto_mas_core.host.utils import constants as _utils_constants
from pydantic import (
    Field,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from .engines import engine_enabled

_MODES = {"脚本": "shared", "用户": "independent", "直控": "native"}
_NOTIFY = {
    "enabled": "Enabled",
    "if_send_statistic": "IfSendStatistic",
    "if_send_mail": "IfSendMail",
    "to_address": "ToAddress",
    "if_server_chan": "IfServerChan",
    "server_chan_key": "ServerChanKey",
}


def _project_input(document, group, target, mapping):
    """将显式提交的 SDK 字段转到既有存储键；拒绝同次请求中的冲突。"""
    source = document.get(group)
    if not isinstance(source, dict):
        return
    remaining = dict(source)
    dest = dict(document.get(target) or {})
    for key, field in mapping.items():
        if key not in remaining:
            continue
        value = remaining.pop(key)
        if key == "mode":
            if not isinstance(value, str) or value not in _MODES:
                raise ValueError("未知的账户配置来源")
            value = _MODES[value]
        if field in dest and dest[field] != value:
            raise ValueError(f"{target}.{field} 与 {group}.{key} 的值不一致")
        dest[field] = value
    document[group] = remaining
    if dest:
        document[target] = dest


def _move_collection(data, old, new):
    for doc in (data, data.get("SubConfigsInfo")):
        if isinstance(doc, dict) and old in doc:
            if new in doc and doc[new] != doc[old]:
                raise ValueError(f"{new} 与 {old} 的集合内容不一致")
            doc[new] = doc.pop(old)


class HSRUserConfig(UserEntry):
    game: Annotated[
        AccountGameBinding, ui(visibility=lambda entry: entry._game_visibility())
    ] = Field(default_factory=AccountGameBinding)

    def _game_visibility(self) -> UiVisibility:
        script = self.parent.parent if self.parent is not None else None
        return (
            UiVisibility.SHOW
            if script is not None
            and script.Game.Enabled
            and script.Game.Platform == "Client"
            else UiVisibility.HIDE
        )

    "HSR账号配置"

    ui_auto_save: ClassVar[bool] = True
    ui_blocks = (
        HostBlock("game_binding"),
        DeclarativeBlock(("Info",)),
        HostBlock("config_restore"),
        PluginBlock(
            "account",
            fallback_groups=(
                "Control",
                "Managed",
                "TaskSwitch",
                "Stage",
                "TaskOpt",
                "Data",
            ),
        ),
        DeclarativeBlock(("Notify",)),
        HostBlock("webhooks"),
    )
    related_config: ClassVar = {}

    class ControlFields(ConfigGroup):
        M7A: bool = Field(
            description="原生来源时是否运行三月七", default_factory=lambda: False
        )

        SRA: bool = Field(
            default_factory=lambda: False,
            description="原生来源（native）时运行哪几个引擎；都没勾时回落到已配置路径的引擎",
        )

    Control: ControlFields = Field(default_factory=ControlFields)

    class DataFields(AccountRunFields, AccountRunStatusFields):
        EchoOfWarCompletedThisWeek: bool = Field(
            default_factory=lambda: False, description="本周是否已完成历战余响"
        )

        EchoOfWarLastCompletionDate: Annotated[
            datetime, tz(_utils_constants.UTC4), ui(format="date")
        ] = Field(
            default_factory=lambda: datetime(2000, 1, 1, tzinfo=_utils_constants.UTC4),
            description="历战余响最近一次完成日期",
        )

        EchoOfWarLastResetWeek: str = Field(
            default_factory=lambda: "2000-W01",
            description='历战余响上次重置 ISO 周（形如 "2025-W23"）',
        )

        M7ARedeemCodeFingerprint: str = Field(
            description="M7A 兑换码指纹", default_factory=lambda: ""
        )

        SRARedeemCodeFingerprint: str = Field(
            default_factory=lambda: "",
            description="兑换码状态指纹（仅状态信息，不保存兑换码明文）",
        )

        WeeklyCompletedThisWeek: bool = Field(
            default_factory=lambda: False,
            description="本周是否已完成周常（仅依据 Data 字段判断）",
        )

        WeeklyLastCompletionDate: Annotated[
            datetime, tz(_utils_constants.UTC4), ui(format="date")
        ] = Field(
            default_factory=lambda: datetime(2000, 1, 1, tzinfo=_utils_constants.UTC4),
            description="周常（差分宇宙/货币战争）最近一次完成日期",
        )

        WeeklyLastResetWeek: str = Field(
            default_factory=lambda: "2000-W01",
            description='周常上次重置 ISO 周（形如 "2025-W23"）',
        )

    Data: DataFields = Field(default_factory=DataFields)

    class InfoFields(
        AccountNameFields, AccountCredentialFields, AccountScriptHookFields
    ):
        Base: Annotated[
            Literal["shared", "independent", "native"],
            legacy(
                group="Info",
                name="Mode",
                convert=_utils_constants.normalize_base_source,
            ),
        ] = Field(
            default_factory=lambda: "shared",
            description="base 来源（shared/independent/native）：shared = 共用托管级计划； independent = 本账号自己的计划；native = 原样运行 SRA / 三月七 当前的原生配置",
        )

        Id: Annotated[str, encrypted()] = Field(
            default_factory=lambda: "", description="账号"
        )

        IfQuickConfig: bool = Field(
            default_factory=lambda: True,
            description="兼容字段；HSR 运行不消费此开关，不提供覆写常规配置",
        )

        Password: Annotated[str, encrypted()] = Field(
            default_factory=lambda: "", description="密码"
        )

        Resource: Annotated[
            Literal["CN-Official"], legacy(group="Info", name="Server")
        ] = Field(default_factory=lambda: "CN-Official", description="游戏服务器")

    Info: InfoFields = Field(default_factory=InfoFields)

    class ManagedFields(ConfigGroup):
        Options: JsonDictString = Field(
            description="托管任务选项 JSON", default_factory=lambda: "{ }"
        )

        TaskMapping: JsonDictString = Field(
            description="托管任务映射 JSON", default_factory=lambda: "{ }"
        )

    Managed: ManagedFields = Field(default_factory=ManagedFields)

    class NotifyFields(ConfigGroup):
        Enabled: bool = Field(default_factory=lambda: False, description="是否启用通知")

        IfSendMail: bool = Field(
            default_factory=lambda: False, description="是否发送邮件"
        )

        IfSendStatistic: bool = Field(
            default_factory=lambda: False, description="是否发送统计信息"
        )

        IfServerChan: bool = Field(
            default_factory=lambda: False, description="是否启用 Server 酱"
        )

        ServerChanKey: Annotated[str, ui(secret=True)] = Field(
            default_factory=lambda: "", description="Server 酱密钥"
        )

        ToAddress: str = Field(default_factory=lambda: "", description="收件地址")

    Notify: NotifyFields = Field(default_factory=NotifyFields)

    class StageFields(ConfigGroup):
        Channel: Literal["CalyxGolden", "CalyxCrimson", "Relic", "Ornament"] = Field(
            description="体力关卡通道", default_factory=lambda: "CalyxGolden"
        )

        ScriptEchoOfWar: JsonDictString = Field(
            description="历战余响脚本原生字段 JSON", default_factory=lambda: "{ }"
        )

        ScriptStage: JsonDictString = Field(
            description="主刷关卡脚本原生字段 JSON", default_factory=lambda: "{ }"
        )

    Stage: StageFields = Field(default_factory=StageFields)

    class TaskOptFields(ConfigGroup):
        EchoOfWarWeekday: Literal[
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
            "Sunday",
        ] = Field(
            description="历战余响开始刷的星期（周一 ~ 周日）",
            default_factory=lambda: "Monday",
        )

    TaskOpt: TaskOptFields = Field(default_factory=TaskOptFields)

    class TaskSwitchFields(ConfigGroup):
        CurrencyWars: bool = Field(
            description="货币战争模块开关", default_factory=lambda: False
        )

        Daily: bool = Field(description="日常模块开关", default_factory=lambda: True)

        DivergentUniverse: bool = Field(
            description="差分宇宙模块开关", default_factory=lambda: False
        )

        ReceiveRewards: bool = Field(
            description="领取奖励模块开关", default_factory=lambda: True
        )

    TaskSwitch: TaskSwitchFields = Field(default_factory=TaskSwitchFields)

    @property
    def Notify_CustomWebhooks(self):
        return self.custom_webhooks

    def _tag_plan(self) -> HSRUserConfig | HSRConfig:
        """标签读计划字段时用的对象。

        ``shared`` 来源的计划在所属 ``HSRConfig`` 的同名组上，经
        ``related_config["ScriptConfig"]`` 找到持有自己的那份托管配置；
        ``independent`` / ``native`` 来源，或找不到所属托管（如未挂到全局配置的
        独立实例）时读自己。
        """
        if self.Info.Base in ("independent", "native"):
            return self
        collection = self.parent
        script = collection.parent if collection is not None else None
        return script if isinstance(script, HSRConfig) else self

    def getTags(self) -> str:
        """生成 HSR 账号标签列表，返回JSON字符串格式的TagItem列表。"""
        tags: list[dict] = []
        server = self.Info.Resource
        server_label_map = {"CN-Official": "官服"}
        server_label = server_label_map.get(server, server or "未知")
        tags.append({"text": f"服务器：{server_label}", "color": "blue"})
        tags.append(_tag_proxy(self))
        tags.append(_tag_remained_days(self))
        now = datetime.now(tz=_utils_constants.UTC4)
        iso_year, iso_week, _ = now.isocalendar()
        current_week = f"{iso_year:04d}-W{iso_week:02d}"
        eow_done = (
            bool(self.Data.EchoOfWarCompletedThisWeek)
            and self.Data.EchoOfWarLastResetWeek == current_week
        )
        tags.append(
            {
                "text": "历战余响：已完成" if eow_done else "历战余响：未完成",
                "color": "green" if eow_done else "orange",
            }
        )
        weekly_done = (
            bool(self.Data.WeeklyCompletedThisWeek)
            and self.Data.WeeklyLastResetWeek == current_week
        )
        plan = self._tag_plan()
        du_on = bool(plan.TaskSwitch.DivergentUniverse)
        cw_on = bool(plan.TaskSwitch.CurrencyWars)
        if weekly_done:
            if du_on:
                weekly_text, weekly_color = ("差分宇宙 已完成", "green")
            elif cw_on:
                weekly_text, weekly_color = ("货币战争 已完成", "green")
            else:
                weekly_text, weekly_color = ("周常 已完成", "green")
        else:
            weekly_text, weekly_color = ("周常：未完成", "orange")
        tags.append({"text": weekly_text, "color": weekly_color})
        tags.append(_tag_notes(self))
        return json.dumps(tags, ensure_ascii=False)

    @classmethod
    def normalize_payload(cls, data):
        data = deepcopy(data)
        _move_collection(data, "Notify_CustomWebhooks", "custom_webhooks")
        data = cls._sdk_patch(data)
        info = data.setdefault("Info", {})
        control = data.get("Control", {})
        if (
            "Base" not in info
            and isinstance(control, dict)
            and str(control.get("Mode") or "").strip().lower() == "direct"
        ):
            info["Base"] = "native"
        elif "Base" not in info and "Mode" not in info:
            info["Base"] = "independent"
        return data

    @virtual_field("Info.Tag")
    def compute_Info_Tag(self):
        try:
            return self.getTags()
        except (ValueError, LookupError, TypeError) as exc:
            return str(exc)

    @model_validator(mode="before")
    @classmethod
    def _sdk_patch(cls, data):
        if isinstance(data, dict):
            data = dict(data)
            _project_input(
                data,
                "info",
                "Info",
                {
                    "name": "Name",
                    "enabled": "Status",
                    "mode": "Base",
                    "if_quick_config": "IfQuickConfig",
                },
            )
            _project_input(data, "notify", "Notify", _NOTIFY)
        return data

    async def _activate_from_payload(self, payload, *, regenerate_uuids=False):
        await super()._activate_from_payload(
            self.normalize_payload(payload), regenerate_uuids=regenerate_uuids
        )

    class Metadata(UserEntry.Info):
        config_path: Virtual[str] = None
        if_quick_config: Virtual[bool] = None
        name: Virtual[str] = None
        enabled: Virtual[bool] = None
        mode: Virtual[Literal["脚本", "用户", "直控"]] = None

    info: Metadata = Field(default_factory=Metadata)

    @virtual_field("info.name")
    def plugin_name(self):
        return self.Info.Name

    @virtual_field("info.config_path")
    def plugin_config_path(self):
        from auto_mas_core import Config

        users = self.parent
        script = users.parent if users is not None else None
        if not isinstance(script, HSRConfig):
            return ""
        return str(Config.data_path / str(script.uid) / str(self.uid))

    @virtual_field("info.if_quick_config")
    def plugin_quick_config(self):
        return self.Info.IfQuickConfig

    @virtual_field("info.enabled")
    def plugin_enabled(self):
        return self.Info.Status

    @virtual_field("info.mode")
    def plugin_mode(self):
        return {"shared": "脚本", "independent": "用户", "native": "直控"}[
            self.Info.Base
        ]

    @virtual_field("info.tags")
    def compute_tags(self):
        tags = json.loads(self.getTags())
        for tag in tags:
            if tag["color"] == "default":
                tag["color"] = "gray"
        return tags

    @virtual_field("ui.hints")
    def _get_ui_hints(self):
        hints = super()._get_ui_hints()
        hints["Info"] = [
            h
            for h in hints["Info"]
            if h["field"] not in {"Resource", "IfQuickConfig", "Tag", "Base"}
        ]
        return hints

    class Notification(UserEntry.Notify):
        enabled: Virtual[bool] = None
        if_send_statistic: Virtual[bool] = None
        if_send_mail: Virtual[bool] = None
        if_server_chan: Virtual[bool] = None
        to_address: Virtual[str] = None
        server_chan_key: Annotated[Virtual[str], ui(secret=True)] = None

    notify: Notification = Field(default_factory=Notification)

    @virtual_field("notify.enabled")
    def plugin_notify_enabled(self):
        return self.Notify.Enabled

    @virtual_field("notify.if_send_statistic")
    def plugin_notify_if_send_statistic(self):
        return self.Notify.IfSendStatistic

    @virtual_field("notify.if_send_mail")
    def plugin_notify_if_send_mail(self):
        return self.Notify.IfSendMail

    @virtual_field("notify.if_server_chan")
    def plugin_notify_if_server_chan(self):
        return self.Notify.IfServerChan

    @virtual_field("notify.to_address")
    def plugin_notify_to_address(self):
        return self.Notify.ToAddress

    @virtual_field("notify.server_chan_key")
    def plugin_notify_server_chan_key(self):
        return self.Notify.ServerChanKey

    @model_serializer(mode="wrap")
    def _serialize(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ):
        document = super()._serialize(handler, info)
        if (
            info.mode == "json"
            and self.activation_state == NodeState.ACTIVE
            and ExportContext.from_dump(info.context).audience in ("persist", "export")
        ):
            document["Notify_CustomWebhooks"] = document.pop("custom_webhooks")
        return document


class HSRConfig(ScriptEntry):
    game: Annotated[
        GameBinding,
        ui(
            visibility=lambda entry: (
                UiVisibility.SHOW
                if entry.Game.Enabled and entry.Game.Platform == "Client"
                else UiVisibility.HIDE
            )
        ),
    ] = Field(default_factory=GameBinding)
    "HSR配置"

    ui_auto_save: ClassVar[bool] = True
    ui_blocks = (
        PluginBlock("installation", fallback_groups=("Info",)),
        DeclarativeBlock(("Game", "Cloud", "Run", "Update")),
        HostBlock("game_binding"),
    )
    related_config: ClassVar = {}

    class CloudFields(ConfigGroup):
        LastLogin: JsonDictString = Field(
            default_factory=lambda: "{ }",
            description="各账号最近一次确认已登录的时间（user_id → ISO 时间），只读展示用， 由运行结束后的写回与「登录云游戏」接口维护",
        )

        LoginTimeoutMinutes: Annotated[int, Field(ge=1, le=9999)] = Field(
            default_factory=lambda: 20,
            description="等待用户在浏览器窗口里手动登录的时间（分钟）",
        )

        MaxQueueMinutes: Annotated[int, Field(ge=1, le=9999)] = Field(
            default_factory=lambda: 60,
            description="最长排队时间（分钟），同时计入每个模块的超时预算",
        )

        UsePaidTime: bool = Field(
            default_factory=lambda: False,
            description="云·星穹铁道（Game.Platform = Cloud）专用，映射到三月七的 cloud_game_* 键 是否允许消耗付费时长走快速排队通道（花钱的开关，默认关）",
        )

    Cloud: CloudFields = Field(default_factory=CloudFields)

    class GameFields(ConfigGroup):
        Enabled: bool = Field(
            default_factory=lambda: True,
            description="是否由 MAS 管理游戏启停、进程监测和窗口操作（仅客户端平台）",
        )

        ForceResolution1920x1080: bool = Field(
            default_factory=lambda: False,
            description="启动游戏时临时覆盖 1920×1080 注册表分辨率",
        )

        # 页面选择游戏目录，同时兼容已保存的 StarRail.exe 路径。
        Path: Annotated[
            NativePath | None,
            path_policy(
                kind="any", must_exist=True, blocked_dirs=STANDARD_BLOCKED_DIRS
            ),
        ] = Field(default_factory=lambda: None, description="游戏路径")

        Platform: Literal["Client", "Cloud"] = Field(
            default_factory=lambda: "Client",
            description="游戏平台：本地客户端 / 云·星穹铁道（MAS 托管浏览器，只用三月七）。 OptionsValidator.correct() 回退的是 options[0]，Client 必须排第一。",
        )

        RedeemCodesOnlyWhenChanged: bool = Field(
            default_factory=lambda: True, description="仅在原生兑换码内容变化时执行兑换"
        )

        WaitTime: Annotated[int, Field(ge=0, le=9999), none_as(0)] = Field(
            default_factory=lambda: 60, description="等待时间（秒）"
        )

    Game: GameFields = Field(default_factory=GameFields)

    class InfoFields(ConfigGroup):
        M7APath: FolderPath = Field(
            default_factory=lambda: None, description="M7A 路径"
        )

        Name: str = Field(
            default_factory=lambda: "新 HSR 托管", description="HSR 托管名称"
        )

        SRAPath: FolderPath = Field(
            default_factory=lambda: None, description="SRA 路径"
        )

        SRAProfile: SRAProfileName = Field(
            default_factory=lambda: "",
            description="SRA 配置档案（%APPDATA%\\SRA\\configs 下的文件名，不含扩展名；空串表示自动）",
        )

    Info: InfoFields = Field(default_factory=InfoFields)

    class ManagedFields(ConfigGroup):
        Options: JsonDictString = Field(
            description="托管任务选项 JSON", default_factory=lambda: "{ }"
        )

        TaskMapping: Annotated[JsonDictString, ui(visibility=UiVisibility.HIDE)] = (
            Field(default_factory=lambda: "{ }")
        )

    Managed: ManagedFields = Field(default_factory=ManagedFields)

    class RunFields(ConfigGroup):
        DailyTimeLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default_factory=lambda: 20,
            description="日常任务超时限制（分钟）",
        )

        LowPerformanceMode: bool = Field(
            default_factory=lambda: False,
            description="低性能兼容模式（仅三月七差分宇宙使用，映射到 weekly_divergent_stable_mode）",
        )

        ProxyTimesLimit: Annotated[int, Field(ge=0, le=9999), none_as(0)] = Field(
            default_factory=lambda: 0, description="代理次数限制"
        )

        RunTimesLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default_factory=lambda: 3, description="失败任务最大尝试次数"
        )

        WeeklyTimeLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default_factory=lambda: 60,
            description="周常任务超时限制（分钟）",
        )

    Run: RunFields = Field(default_factory=RunFields)

    class StageFields(ConfigGroup):
        Channel: Literal["CalyxGolden", "CalyxCrimson", "Relic", "Ornament"] = Field(
            description="体力关卡通道", default_factory=lambda: "CalyxGolden"
        )

        ScriptEchoOfWar: JsonDictString = Field(
            description="历战余响脚本原生字段 JSON", default_factory=lambda: "{ }"
        )

        ScriptStage: JsonDictString = Field(
            description="主刷关卡脚本原生字段 JSON", default_factory=lambda: "{ }"
        )

    Stage: StageFields = Field(default_factory=StageFields)

    class TaskMappingFields(ConfigGroup):
        CurrencyWars: Literal["M7A", "SRA"] = Field(
            description="货币战争模块执行脚本", default_factory=lambda: "SRA"
        )

        Daily: Literal["M7A", "SRA"] = Field(
            description="日常模块执行脚本", default_factory=lambda: "SRA"
        )

        DivergentUniverse: Literal["M7A", "SRA"] = Field(
            description="差分宇宙模块执行脚本", default_factory=lambda: "SRA"
        )

        ReceiveRewards: Literal["M7A", "SRA"] = Field(
            description="领取奖励模块执行脚本", default_factory=lambda: "SRA"
        )

    TaskMapping: TaskMappingFields = Field(default_factory=TaskMappingFields)

    class TaskOptFields(ConfigGroup):
        EchoOfWarWeekday: Literal[
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
            "Sunday",
        ] = Field(
            description="历战余响开始刷的星期（周一 ~ 周日）",
            default_factory=lambda: "Monday",
        )

    TaskOpt: TaskOptFields = Field(default_factory=TaskOptFields)

    class TaskSwitchFields(ConfigGroup):
        CurrencyWars: bool = Field(
            description="货币战争模块开关", default_factory=lambda: False
        )

        Daily: bool = Field(description="日常模块开关", default_factory=lambda: True)

        DivergentUniverse: bool = Field(
            description="差分宇宙模块开关", default_factory=lambda: False
        )

        ReceiveRewards: bool = Field(
            description="领取奖励模块开关", default_factory=lambda: True
        )

    TaskSwitch: TaskSwitchFields = Field(default_factory=TaskSwitchFields)

    class UpdateFields(ConfigGroup):
        AutoUpdateMode: Literal["Off", "BeforeRun", "AfterRun"] = Field(
            default_factory=lambda: "BeforeRun",
            description="SRA、三月七的自动更新：Off 关闭，BeforeRun 在任务开始前由 MAS 检查、下载、校验并安装。默认运行前更新；旧配置 AfterRun 兼容为运行前执行，显式关闭保持关闭。",
        )

        Channel: Literal["stable", "beta"] = Field(
            default_factory=lambda: "stable",
            description="更新渠道，两个引擎共用。Mirror 酱还支持 alpha，**故意不开放**—— 那是项目方的内部验证档。这两个值必须与前端选项和 schema 的 Literal 一致，三处任一多给一档，用户选了就会 422 或被静默纠回默认值。",
        )

        M7ASource: Literal["GitHub", "MirrorChyan"] = Field(
            default_factory=lambda: "GitHub",
            description="下载源按引擎拆开：两者可用的源本就不同，共用一项给不出不同默认值。 版本检查恒走 Mirror 酱的免 CDK 接口（自建站没有 latest 接口，只能用 tag 拼 URL，靠这条口径补上）；这里只决定字节从哪来，且**不做自动 分流**——选了 Mirror 酱而 CDK 不可用时报明原因并跳过，不悄悄换成 GitHub，用户得知道自己在从哪下载。 M7A 没有上 AUTO-MAS 自建站，所以只有两个源，默认 GitHub。",
        )

        MirrorChyanCDK: Annotated[str, encrypted()] = Field(
            default_factory=lambda: "",
            description="Mirror 酱 CDK，由用户自己填，**不做全局兜底**：全局那个服务的是 AUTO-MAS 自身的更新，和外部脚本不是一回事，串在一起只会让人猜自己 在用哪个。选 Mirror 酱作为下载源时这一项必填。",
        )
        SRASource: Literal["AutoSite", "GitHub", "MirrorChyan"] = Field(
            default_factory=lambda: "AutoSite",
            description="SRA 默认自建站：免 CDK、不限流、sha256 与 GitHub 逐字节一致，且 SRA 上游 CI 会主动往这里推送，其自带更新器也有 AUTO-MAS 这一档。",
        )

    Update: UpdateFields = Field(default_factory=UpdateFields)
    users: ConfigCollection[HSRUserConfig] = collection(HSRUserConfig)

    @property
    def UserData(self):
        return self.users

    class Metadata(ScriptEntry.Info):
        name: Virtual[str] = None

    info: Metadata = Field(default_factory=Metadata)

    @virtual_field("info.name")
    def plugin_name(self):
        return self.Info.Name

    @model_validator(mode="before")
    @classmethod
    def _sdk_patch(cls, data):
        if isinstance(data, dict):
            data = dict(data)
            _project_input(data, "info", "Info", {"name": "Name"})
        return data

    @classmethod
    def normalize_payload(cls, document):
        data = deepcopy(document)
        _move_collection(data, "UserData", "users")
        return cls._sdk_patch(data)

    async def _activate_from_payload(self, payload, *, regenerate_uuids=False):
        data = self.normalize_payload(payload)
        run = data.get("Run")
        if (
            isinstance(run, dict)
            and run.get("ExecutionSession") == "desktop"
            and "execution_session" not in data
        ):
            # 只抢救未接管的 5.10.0-beta.1 旧档。空清单也是旧默认值；
            # LegacyMigrated 标记可分辨清单是否已经接管（包括移除最后一项）。
            from auto_mas_core import Config

            legacy = Config.setting.DesktopSession
            if not (
                legacy.LegacyMigrated or legacy.QueueSessionsMigrated or legacy.Targets
            ):
                data["execution_session"] = {"target": "child_session"}
        await super()._activate_from_payload(data, regenerate_uuids=regenerate_uuids)

    @virtual_field("ui.hints")
    def _get_ui_hints(self):
        hints = super()._get_ui_hints()
        cloud = self.Game.Platform == "Cloud"
        m7a_configured = engine_enabled("M7A") and bool(self.Info.M7APath)
        sra_configured = engine_enabled("SRA") and bool(self.Info.SRAPath)
        for group, hidden in {
            "Game": (
                {
                    "Enabled",
                    "Path",
                    "ForceResolution1920x1080",
                    "WaitTime",
                    "RedeemCodesOnlyWhenChanged",
                }
                if cloud
                else (
                    {"WaitTime", "ForceResolution1920x1080"}
                    if not self.Game.Enabled
                    else set()
                )
            ),
            "Cloud": {"LastLogin"} if cloud else set(self.Cloud.__class__.model_fields),
            "Run": {"ExecutionSession"}
            | (set() if m7a_configured else {"LowPerformanceMode"}),
            "Update": (set() if sra_configured else {"SRASource"})
            | (set() if m7a_configured else {"M7ASource"})
            | (
                set()
                if (m7a_configured and self.Update.M7ASource == "MirrorChyan")
                or (sra_configured and self.Update.SRASource == "MirrorChyan")
                else {"MirrorChyanCDK"}
            ),
        }.items():
            hints[group] = [
                hint for hint in hints[group] if hint["field"] not in hidden
            ]
        return hints

    @model_serializer(mode="wrap")
    def _serialize(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ):
        document = super()._serialize(handler, info)
        if (
            info.mode == "json"
            and self.activation_state == NodeState.ACTIVE
            and ExportContext.from_dump(info.context).audience in ("persist", "export")
        ):
            document["UserData"] = document.pop("users")
        return document
