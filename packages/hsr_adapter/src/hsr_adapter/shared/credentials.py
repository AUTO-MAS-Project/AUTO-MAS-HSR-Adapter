from typing import Any

from auto_mas_core.host.utils import get_logger

logger = get_logger("HSR 切号")

SRA_SWITCH_UNAVAILABLE = "本地切号需要可用的 SRA 引擎。请启用 SRA 并设置路径后重试"


def _user_credential(user_config: Any, key: str) -> str:
    """Read the old-dev account credential from ``Info``."""

    return str(getattr(user_config.Info, key) or "")


def _is_config_value_readable(user_config: Any, group: str, key: str) -> bool:
    """检查配置项当前存储值是否能通过自身 validator。"""

    from auto_mas_core.host.config import EncryptedValue
    from auto_mas_core.host.utils import dpapi_decrypt

    value = getattr(user_config.effective, group).__dict__.get(key)
    if not isinstance(value, EncryptedValue) or not value.ciphertext():
        return True
    try:
        dpapi_decrypt(value.ciphertext().removeprefix("DPAPI:"))
    except Exception:
        return False
    return True


def resolve_sra_start_mode_from_credentials(
    account_id: str,
    password: str,
    user_name: str,
) -> str:
    """根据账号密码明文选择 SRA StartGame 模式。"""

    if account_id.strip() and password.strip():
        return "switch"

    logger.warning(
        f"账号「{user_name}」未配置账号或密码，"
        f"SRA StartGame 将使用当前已记住账号进入游戏；"
        f"若客户端停在登录页，需要手动登录，否则任务会失败。"
    )
    return "remembered"


def resolve_sra_start_mode(user_config: Any, user_name: str) -> str:
    """根据用户账号密码情况选择 SRA StartGame 模式。"""

    return resolve_sra_start_mode_from_credentials(
        _user_credential(user_config, "Id"),
        _user_credential(user_config, "Password"),
        user_name,
    )


def user_needs_account_switch(user_config: Any) -> bool:
    """判断用户是否配置了可用于切号的账号密码。"""

    plain_id = _user_credential(user_config, "Id")
    plain_pw = _user_credential(user_config, "Password")
    return bool(plain_id.strip() and plain_pw.strip())


def check_user_credentials(user_config: Any, user_name: str) -> str:
    """校验账号密码密文可读；空账号密码时交给 SRA 当前登录态。"""

    if not _is_config_value_readable(user_config, "Info", "Id"):
        return (
            f"账号「{user_name}」的账号密文损坏或当前 Windows 用户无法解密，"
            "请重新设置账号"
        )
    decrypted_id = _user_credential(user_config, "Id")
    if not decrypted_id or not decrypted_id.strip():
        logger.warning(
            f"账号「{user_name}」的账号为空，SRA StartGame 将使用当前已记住账号进入游戏"
        )
        return "Pass"

    if not _is_config_value_readable(user_config, "Info", "Password"):
        return (
            f"账号「{user_name}」的密码密文损坏或当前 Windows 用户无法解密，"
            "请重新设置密码"
        )
    decrypted_pw = _user_credential(user_config, "Password")
    if not decrypted_pw or not decrypted_pw.strip():
        logger.warning(
            f"账号「{user_name}」的密码为空，SRA StartGame 将使用当前已记住账号进入游戏"
        )
        return "Pass"

    logger.debug(f"账号「{user_name}」的账号密码校验通过（已确认可解密）")
    return "Pass"
