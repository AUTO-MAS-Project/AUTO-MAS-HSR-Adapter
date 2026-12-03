"""无需面板会话的 HSR 公开操作，沿用旧 HTTP 的输入及响应格式。"""

from typing import Any, Literal

from auto_mas_core import Plugin, PluginBusyError
from fastapi import APIRouter
from pydantic import BaseModel, Field

from .api_models import (
    HSRCapabilitiesData,
    HSRCloudLoginData,
    HSRManagedConfigData,
    HSRSRAProfilesData,
    HSRStageOptionsData,
    HSRUpdateData,
)
from .api_service import HSRApiReply

router = APIRouter(prefix="/api/plugin/hsr_adapter/tools", tags=["HSR"])


class HSRToolOut[DataT: BaseModel](BaseModel):
    code: int = Field(default=200, description="状态码")
    status: str = Field(default="success", description="操作状态")
    message: str = Field(default="操作成功", description="操作消息")
    data: DataT | None = None


class HSRUpdateIn(BaseModel):
    scriptId: str = Field(description="HSR 托管配置 ID")
    engine: Literal["M7A", "SRA"] = Field(description="要操作的外部脚本引擎")
    action: Literal["check", "apply"] = Field(
        default="check", description="check 只查版本，apply 检查并安装更新"
    )


class HSRCloudLoginIn(BaseModel):
    scriptId: str = Field(description="HSR 托管配置 ID")
    userId: str = Field(description="要登录云·星穹铁道的账号 ID")


async def _call(operation: str, *args: str | None) -> dict[str, Any]:
    method = Plugin.services.get(f"hsr.adapter.v1.{operation}")
    if method is None:
        return HSRApiReply.error(503, "请安装并启用 HSR 托管插件").out_fields()
    try:
        reply = await method(*args)
    except PluginBusyError as error:
        reply = HSRApiReply.error(503, str(error))
    return reply.out_fields()


@router.get(
    "/stage-options",
    operation_id="hsr_stage_options",
    summary="获取 HSR 体力副本动态选项",
    openapi_extra={"x-auto-mas-mcp": True},
)
async def stage_options(
    scriptId: str | None = None,
    engine: Literal["M7A", "SRA"] = "M7A",
    userId: str | None = None,
    slot: Literal["main", "eow"] = "main",
) -> HSRToolOut[HSRStageOptionsData]:
    """按引擎返回托管的原生副本选项。userId 用于校验归属，slot 为兼容参数。"""
    reply = await _call("stage_options", scriptId, engine, userId)
    return HSRToolOut[HSRStageOptionsData].model_validate(reply)


@router.get(
    "/capabilities",
    operation_id="hsr_capabilities",
    summary="获取 HSR 能力快照",
    openapi_extra={"x-auto-mas-mcp": True},
)
async def capabilities(scriptId: str | None = None) -> HSRToolOut[HSRCapabilitiesData]:
    """查询指定托管的可用引擎和任务。"""
    reply = await _call("capabilities", scriptId)
    return HSRToolOut[HSRCapabilitiesData].model_validate(reply)


@router.post(
    "/update",
    operation_id="hsr_update",
    summary="检查或执行 HSR 外部脚本更新",
    openapi_extra={"x-auto-mas-mcp": True},
)
async def update(data: HSRUpdateIn) -> HSRToolOut[HSRUpdateData]:
    """默认只检查版本。指定 apply 时，检查并安装所选 M7A 或 SRA 引擎的更新。"""
    reply = await _call("update", data.scriptId, data.engine, data.action)
    return HSRToolOut[HSRUpdateData].model_validate(reply)


@router.post(
    "/cloud-login",
    operation_id="hsr_cloud_login",
    summary="为 HSR 账号登录云·星穹铁道",
    openapi_extra={"x-auto-mas-mcp": True},
)
async def cloud_login(data: HSRCloudLoginIn) -> HSRToolOut[HSRCloudLoginData]:
    """打开账号的云浏览器，等待用户在窗口中登录，成功后保存登录时间。"""
    reply = await _call("cloud_login", data.scriptId, data.userId)
    return HSRToolOut[HSRCloudLoginData].model_validate(reply)


@router.get(
    "/managed-config",
    operation_id="hsr_managed_config",
    summary="获取 HSR 托管配置字段",
    openapi_extra={"x-auto-mas-mcp": True},
)
async def managed_config(
    scriptId: str | None = None, userId: str | None = None
) -> HSRToolOut[HSRManagedConfigData]:
    """按账号配置来源读取共享或独立计划。省略 userId 时读取托管共享计划。"""
    reply = await _call("managed_config", scriptId, userId)
    return HSRToolOut[HSRManagedConfigData].model_validate(reply)


@router.get(
    "/sra-profiles",
    operation_id="hsr_sra_profiles",
    summary="获取 HSR 可选的 SRA 配置档案",
    openapi_extra={"x-auto-mas-mcp": True},
)
async def sra_profiles(scriptId: str | None = None) -> HSRToolOut[HSRSRAProfilesData]:
    """列出 SRA 配置档案，标出指定托管当前生效的档案。"""
    reply = await _call("sra_profiles", scriptId)
    return HSRToolOut[HSRSRAProfilesData].model_validate(reply)
