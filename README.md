# AUTO-MAS HSR Adapter

AUTO-MAS 的星穹铁道托管由三个独立发行的插件组成。

| 发行包 | 源码目录 | 用途 |
| --- | --- | --- |
| `auto-mas-hsr-m7a` | `packages/hsr_m7a` | 三月七引擎 |
| `auto-mas-hsr-sra` | `packages/hsr_sra` | SRA 引擎 |
| `auto-mas-hsr-adapter` | `packages/hsr_adapter` | HSR 托管与账号编排 |

在支持 HSR 插件的 AUTO-MAS 版本中，已有托管会根据保存的三月七和 SRA 路径安装对应插件。新建托管时，在插件中心启用 HSR 托管，再在托管设置中选择所用引擎的安装目录。账号、队列和历史沿用原来的 ID。三个包均要求 `auto-mas-core>=5,<6`。

## 开发与验证

将 `AUTO_MAS_HOST_REPO` 指向 AUTO-MAS 源码目录。用该宿主安装了开发依赖的 Python 在本仓运行 `python -m pytest tests -q`。

- 对照内置版本时，运行 `python scripts/compare_builtin_engines.py <内置版宿主目录>`。参考提交为 `8762e190e137184564efb44376bb6810994e9a89`。
- 验证旧档升级时，运行 `python scripts/check_host_migration.py --host <新版宿主目录> --version v1.11 --engines M7A SRA`。脚本在临时目录创建旧档并连续启动两次。可用 `--wheels <目录>` 指定候选 wheel，或省略它从包源安装。也可指定 v2.1、v2.2 或单个引擎。

## HSR MCP 工具

支持插件工具发现的宿主会在 HSR 托管启用后列出以下工具。工具通过 `/api/plugin/hsr_adapter/tools` 下的公开路由调用，以 `scriptId`、`userId` 等参数定位配置，无需页面会话头。账号和安装面板继续通过 `panel.request` 调用各自的页面路由。

| MCP 工具 | 对应的旧 `/api/scripts/hsr` 操作 |
| --- | --- |
| `hsr_capabilities` | `GET /capabilities` |
| `hsr_managed_config` | `GET /managed-config` |
| `hsr_stage_options` | `GET /stage-options` |
| `hsr_sra_profiles` | `GET /sra-profiles` |
| `hsr_update` | `POST /update` |
| `hsr_cloud_login` | `POST /cloud-login` |

工具沿用旧接口的业务响应，请检查 `code` 和 `message`。服务未注册时，业务结果为 `code: 503` 并提示「请安装并启用 HSR 托管插件」。插件未安装或停用时，宿主会移除这些工具，访问插件地址会收到 HTTP 404 和「插件未挂载接口」。旧宿主路径仍提供原有的缺席提示。

## 发布

手动运行 `publish.yml` 会验收全部发行包，不上传 PyPI，也不创建 GitHub Release。

每个包独立发布。在已合入 `main` 的提交上推送 `<发行包名>-v<版本>` 标签，版本须等于对应目录中 `pyproject.toml` 的版本。`publish.yml` 构建并检查 wheel 和源码包，再通过与发行包同名的 GitHub Environment 向 PyPI 发布。
