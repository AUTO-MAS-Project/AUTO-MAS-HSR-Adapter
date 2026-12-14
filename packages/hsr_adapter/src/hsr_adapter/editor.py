"""面板从宿主签发的页面上下文定位账号和托管，共享计划只写当前宿主。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from auto_mas_core import Config, Plugin
from auto_mas_core.host.config import config_manager
from auto_mas_core.host.utils import UTC4
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from . import api_service
from .config import HSRConfig, HSRUserConfig
from .engines import engine_enabled
from .shared.settings import resolve_run_engines

router = APIRouter(prefix="/api/plugin/hsr_adapter", include_in_schema=False)
Engine = Literal["M7A", "SRA"]
Module = Literal["Daily", "ReceiveRewards", "DivergentUniverse", "CurrencyWars"]


def _target(request: Request, page: str, *, write: bool = False):
    headers = request.headers
    if (
        headers.get("x-plugin-ui-provider") != "hsr_adapter"
        or headers.get("x-plugin-ui-page") != page
    ):
        raise HTTPException(403, "请求与 HSR 编辑页面不匹配")
    activation = headers.get("x-plugin-ui-activation", "")
    if Plugin.validate_frontend_activation("hsr_adapter", activation) is None:
        raise HTTPException(409, "编辑页面已失效，请重新打开")
    try:
        script = Config.ScriptConfig[UUID(headers["x-plugin-ui-script"])]
        if not isinstance(script, HSRConfig):
            raise KeyError
        user = (
            script.users[UUID(headers["x-plugin-ui-user"])]
            if page == "account"
            else None
        )
        if page == "installation" and headers.get("x-plugin-ui-user"):
            raise KeyError
    except (ValueError, KeyError):
        raise HTTPException(403, "编辑对象不属于当前 HSR 页面") from None
    if page not in Plugin.frontend_block_pages(user if user is not None else script):
        raise HTTPException(403, "页面未绑定到当前配置")
    if write and (script.is_locked or (user is not None and user.is_locked)):
        raise HTTPException(409, "配置正在使用")
    return script, user


def _data(reply):
    if reply.code != 200:
        raise HTTPException(reply.code, reply.message or "HSR 操作失败")
    return reply.data


def _engine_state(engine: Engine) -> Literal["enabled", "missing", "manual"]:
    name = f"hsr_{engine.lower()}"
    record = Config.plugin_registry.by_name(name)
    if record is not None:
        if record.info.state == "enabled" and engine_enabled(engine):
            return "enabled"
        return "manual"
    uninstalled = getattr(Config.setting.plugin, "uninstalled", ())
    return "manual" if name in uninstalled else "missing"


@router.get("/installation")
async def installation(request: Request):
    script, _ = _target(request, "installation")
    sid = str(script.uid)
    result = {
        "capabilities": _data(await api_service.get_capabilities(sid)),
        "cloud": script.Game.Platform == "Cloud",
        "engines": {engine: _engine_state(engine) for engine in ("M7A", "SRA")},
    }
    if (
        script.Info.SRAPath
        and not result["cloud"]
        and result["engines"]["SRA"] == "enabled"
    ):
        result["profiles"] = _data(await api_service.get_sra_profiles(sid))
    return result


class EngineAction(BaseModel):
    engine: Engine


class EngineInstallation(EngineAction):
    automatic: bool = False


class EnginePath(EngineAction):
    path: str


@router.post("/check-path")
async def check_path(request: Request, body: EnginePath):
    _target(request, "installation", write=True)
    exe = "SRA-cli.exe" if body.engine == "SRA" else "March7th Assistant.exe"
    if not (Path(body.path) / exe).is_file():
        raise HTTPException(400, f"所选目录中没有 {exe}")
    return {"ok": True}


@router.post("/install-engine")
async def install_engine(request: Request, body: EngineInstallation):
    from auto_mas_core.execution_session import authenticated_local_tool

    from .installation import enable_engine

    script, _ = _target(request, "installation", write=True)
    action = "automatic" if body.automatic else "manual"
    scope = f"installation:{script.uid}:{body.engine}:{action}"
    if (
        request.client is None
        or request.client.host not in {"::1", "127.0.0.1"}
        or not authenticated_local_tool(
            "hsr_adapter",
            request.headers["x-plugin-ui-activation"],
            scope,
            request.headers.get("x-mas-local-tool", ""),
        )
    ):
        raise HTTPException(403, "请在本机桌面客户端安装引擎")
    if body.automatic:
        if _engine_state(body.engine) != "missing":
            return {"message": None}
        root = getattr(script.Info, body.engine + "Path")
        exe = "SRA-cli.exe" if body.engine == "SRA" else "March7th Assistant.exe"
        if not root or not (Path(root) / exe).is_file():
            raise HTTPException(409, "引擎路径已改变，请重新选择")
    return {"message": await enable_engine(body.engine)}


class UpdateAction(EngineAction):
    action: Literal["check", "apply"]


@router.post("/update")
async def update(request: Request, body: UpdateAction):
    script, _ = _target(request, "installation", write=body.action == "apply")
    reply = await api_service.update_engine(str(script.uid), body.engine, body.action)
    return {"code": reply.code, **reply.out_fields()}


@router.post("/cloud-login")
async def login(request: Request):
    script, user = _target(request, "account", write=True)
    reply = await api_service.cloud_login(str(script.uid), str(user.uid))
    return {"code": reply.code, **reply.out_fields()}


@router.get("/account")
async def account(request: Request):
    script, user = _target(request, "account")
    sid, uid = str(script.uid), str(user.uid)
    caps = _data(await api_service.get_capabilities(sid))
    mode = user.Info.Base
    owner = script if mode == "shared" else user
    result = {
        "capabilities": caps,
        "mode": mode,
        "cloud": script.Game.Platform == "Cloud",
        "lastLogin": json.loads(script.Cloud.LastLogin).get(uid),
        "control": user.Control.model_dump(),
        "progress": user.Data.model_dump(mode="json"),
        "week": datetime.now(UTC4).strftime("%G-W%V"),
    }
    if mode != "native":
        result.update(
            plan={
                k: getattr(owner, k).model_dump()
                for k in ("TaskSwitch", "TaskOpt", "Stage")
            },
            managed=_data(await api_service.get_managed_config(sid, uid)),
        )
    return result


@router.get("/stages")
async def stages(request: Request, engine: Engine):
    script, user = _target(request, "account")
    return _data(
        await api_service.get_stage_options(str(script.uid), engine, str(user.uid))
    )


class SourceSelection(BaseModel):
    mode: Literal["native", "shared", "independent"]


@router.post("/source")
async def source(request: Request, body: SourceSelection):
    async with config_manager.execution_gate():
        script, user = _target(request, "account", write=True)
        patch = {"Info": {"Base": body.mode}}
        if (
            body.mode == "native"
            and user.Info.Base != "native"
            and not (user.Control.M7A or user.Control.SRA)
        ):
            patch["Control"] = dict.fromkeys(resolve_run_engines(script), True)
        await user.update(HSRUserConfig.model_validate(patch))


class ProgressAction(BaseModel):
    kind: Literal["EchoOfWar", "Weekly"]
    completed: bool


@router.post("/progress")
async def progress(request: Request, body: ProgressAction):
    async with config_manager.execution_gate():
        _, user = _target(request, "account", write=True)
        today = datetime.now(UTC4)
        stamp = (
            today.replace(hour=0, minute=0, second=0, microsecond=0)
            if body.completed
            else datetime(2000, 1, 1, tzinfo=UTC4)
        )
        values = {
            body.kind + "CompletedThisWeek": body.completed,
            body.kind + "LastResetWeek": today.strftime("%G-W%V"),
            body.kind + "LastCompletionDate": stamp,
        }
        await user.update(HSRUserConfig.model_validate({"Data": values}))


class PlanAction(BaseModel):
    owner: Literal["shared", "independent"]
    action: Literal["toggle", "mapping", "option", "reset", "drop", "stage", "weekday"]
    module: Module
    engine: Engine
    key: str = ""
    keys: list[str] = Field(default_factory=list)
    value: Any = None
    previous: str | None = None


def _plan_patch(entry, body: PlanAction):
    action, module, engine = body.action, body.module, body.engine
    if action == "toggle":
        if not isinstance(body.value, bool):
            raise ValueError("模块启用状态必须为布尔值")
        return {"TaskSwitch": {module: body.value}}
    if action == "mapping":
        if isinstance(entry, HSRConfig):
            return {"TaskMapping": {module: engine}}
        mapping = json.loads(entry.Managed.TaskMapping)
        mapping[module] = engine
        return {"Managed": {"TaskMapping": json.dumps(mapping, ensure_ascii=False)}}
    if action == "weekday":
        return {"TaskOpt": {"EchoOfWarWeekday": body.value}}
    if action == "stage":
        if body.key not in {"Channel", "ScriptStage", "ScriptEchoOfWar"}:
            raise ValueError("未知的副本选项")
        if body.previous != getattr(entry.Stage, body.key):
            raise HTTPException(409, "副本设置已改变，请重新选择")
        value = (
            body.value
            if body.key == "Channel"
            else json.dumps(body.value, ensure_ascii=False)
        )
        if body.key != "Channel" and not isinstance(body.value, dict):
            raise ValueError("副本选择必须是对象")
        return {"Stage": {body.key: value}}
    options = json.loads(entry.Managed.Options)
    tasks = options.setdefault(engine, {})
    if action == "reset":
        tasks.pop(module, None)
    else:
        fields = tasks.setdefault(module, {})
        if action == "drop":
            for key in body.keys:
                fields.pop(key, None)
        else:
            if not body.key:
                raise ValueError("缺少设置项")
            fields[body.key] = body.value
        if not fields:
            tasks.pop(module, None)
    if not tasks:
        options.pop(engine, None)
    return {"Managed": {"Options": json.dumps(options, ensure_ascii=False)}}


@router.post("/plan")
async def change_plan(request: Request, body: PlanAction):
    async with config_manager.execution_gate():
        script, user = _target(request, "account", write=True)
        if body.owner != user.Info.Base:
            raise HTTPException(409, "配置来源已切换，请刷新")
        owner = script if body.owner == "shared" else user
        try:
            patch = type(owner).model_validate(_plan_patch(owner, body))
            await owner.update(patch)
        except (ValueError, ValidationError) as error:
            raise HTTPException(400, "任务设置的值无效") from error
