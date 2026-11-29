"""托管页字段与运行时用相同的引擎配置发现入口。"""

import hashlib
import json

from ..engines import service


def list_managed_modules(engine, script_config, user_config=None):
    return service(engine, "describe_fields")(script_config, user_config)


def redeem_code_fingerprint(engine: str, script_config) -> str:
    """Return a stable hash of an engine's native redeem-code payload only."""

    normalized = str(engine or "").strip().upper()
    if normalized == "SRA":
        _source, payload = service("SRA", "load_config")(script_config)
        value = (payload.get("receiveRewards") or {}).get("redeemCodes")
    elif normalized == "M7A":
        payload = service("M7A", "load_config")(script_config)
        value = payload.get("redemption_code")
    else:
        raise ValueError(f"不支持的 HSR 兑换码引擎：{engine!r}")
    canonical = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
