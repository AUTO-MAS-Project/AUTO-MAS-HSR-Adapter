# AUTO-MAS HSR Adapter

AUTO-MAS 的星穹铁道托管由三个独立发行的插件组成。

| 发行包 | 源码目录 | 用途 |
| --- | --- | --- |
| `auto-mas-hsr-m7a` | `packages/hsr_m7a` | 三月七引擎 |
| `auto-mas-hsr-sra` | `packages/hsr_sra` | SRA 引擎 |
| `auto-mas-hsr-adapter` | `packages/hsr_adapter` | HSR 托管与账号编排 |

每个包独立发布。在已合入 `main` 的提交上推送 `<发行包名>-v<版本>` 标签，版本须等于对应目录中 `pyproject.toml` 的版本。`publish.yml` 构建并检查 wheel 和源码包，再通过与发行包同名的 GitHub Environment 向 PyPI 发布。
