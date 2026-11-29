"""统一 HSR 托管及其公开查询服务。"""

from auto_mas_core import (
    Config,
    ScriptAdapterPlugin,
    ScriptEntry,
    ScriptTypeDecl,
    TaskMode,
)

from . import api_service
from .config import HSRConfig, HSRUserConfig
from .editor import router
from .expander import HSRExpander
from .migration import archive_legacy_direct_for_upgrade, migrate_legacy_user_payload
from .tools.restore_service import RESTORE_POOLS


def game_binding_enabled(config, patch):
    game = patch.get("Game", {})
    return bool(game.get("Enabled", config.Game.Enabled)) and (
        game.get("Platform", config.Game.Platform) == "Client"
    )


class HSRAdapter(ScriptAdapterPlugin):
    script_type_key = "HSR"
    api_router = router
    decl = ScriptTypeDecl(
        script_type=HSRConfig,
        user_type=HSRUserConfig,
        supported_modes=(TaskMode.AUTO_PROXY,),
        expander_class=HSRExpander,
        prefetch_check=HSRExpander.check_prefetch,
        activity_game="starrail",
        game_kinds=("client",),
        game_binding_enabled=game_binding_enabled,
        desktop_session_check=lambda config, elevated: None,
        restore_pools=tuple(RESTORE_POOLS),
        new_user_defaults=lambda: {"Info": {"Base": "native"}},
    )
    provides_services = {
        "hsr.adapter.v1.contract": "contract_version",
        "hsr.adapter.v1.prepare_legacy": "prepare_legacy",
        "hsr.adapter.v1.capabilities": "capabilities",
        "hsr.adapter.v1.managed_config": "managed_config",
        "hsr.adapter.v1.stage_options": "stage_options",
        "hsr.adapter.v1.sra_profiles": "sra_profiles",
        "hsr.adapter.v1.update": "update_engine",
        "hsr.adapter.v1.cloud_login": "cloud_login",
    }

    capabilities = staticmethod(api_service.get_capabilities)
    managed_config = staticmethod(api_service.get_managed_config)
    stage_options = staticmethod(api_service.get_stage_options)
    sra_profiles = staticmethod(api_service.get_sra_profiles)
    update_engine = staticmethod(api_service.update_engine)
    cloud_login = staticmethod(api_service.cloud_login)

    @staticmethod
    def contract_version():
        return 1

    @staticmethod
    async def prepare_legacy(script_path):
        notice = await archive_legacy_direct_for_upgrade(script_path)
        return {HSRUserConfig: migrate_legacy_user_payload}, notice

    async def pre_enable(self):
        current = Config.script_classes.get("HSR")
        if current is not None and not issubclass(current, ScriptEntry):
            raise ValueError("当前主程序仍内置 HSR 托管，请在升级主程序后启用此插件")
        references = {"ScriptConfig": Config.ScriptConfig, "games": Config.GameConfig}
        HSRConfig.related_config = references
        HSRUserConfig.related_config = references
