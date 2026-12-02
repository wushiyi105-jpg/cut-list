# Cut List v0.1.3 发布证据

## 版本与提交

- 版本：`0.1.3`
- 标签：`v0.1.3`（annotated tag）
- tag object：`721962010b1a1ab1c61030b56e0eb54ea4bd3c71`
- 目标提交：`f1898c5efc802dfc727b63f6d56f9b278264d198`
- Release：https://github.com/wushiyi105-jpg/cut-list/releases/tag/v0.1.3
- 发布时间：`2026-12-02T03:39:25Z`
- Release ID：`465781942`
- 发布证据提交：`46703cffefc1d6a071a7c9036106b56b0c59e6b7`
- 发布后文档提交：`deb2093ff093cad7f5d5e590dd9cfe90239cb4a0`

## CI

| 触发 | Run ID | Job ID | 结果 | 链接 |
| --- | --- | --- | --- | --- |
| `master` push | `46803838998` | `143196744606` | success | https://github.com/wushiyi105-jpg/cut-list/actions/runs/46803838998 |
| `v0.1.3` tag push | `46804053508` | `143197477075` | success | https://github.com/wushiyi105-jpg/cut-list/actions/runs/46804053508 |
| 发布证据文档 `46703cf` | `46804619263` | `143199393218` | success | https://github.com/wushiyi105-jpg/cut-list/actions/runs/46804619263 |
| 发布后文档 `deb2093` | `46805332192` | `143201805346` | success | https://github.com/wushiyi105-jpg/cut-list/actions/runs/46805332192 |

上述 CI 均通过：`uv sync --locked`、`ruff`、`mypy`、pytest、JUnit 统计、coverage 上传、`alembic upgrade head`。

## 测试与静态检查

- 本地：`27 passed`，0 failures / 0 errors / 0 skipped，JUnit `20.362s`
- 覆盖率：`78.95%`，1,155 / 1,463 行
- CI artifact：`pytest-report`，27 tests，0 failures / 0 errors / 0 skipped，JUnit `1.660s`，覆盖率同为 `78.95%`
- `ruff check .`：通过
- `mypy cut_list`：20 个源文件，0 问题
- `uv lock --check`：通过
- `uv sync --locked`：通过
- `alembic upgrade head`：在干净数据库上通过

## UI 证据

- 7 张同提交 Edge 截图，1280 与 390 均无页面横向溢出
- UI JSON 35 项布尔检查全 true
- 覆盖：结果页 AI 入口、发送范围确认、复核结果、保存、旧页面 409、冲突恢复、手机 390
- 保存后 revision 2；后台并发更新到 3；旧页面 409 保留输入并回填 revision；恢复后保存成功
- 复核单 Markdown 导出 1,994 bytes，含四段正文和工具轨迹

## 工具分支

- `partial-oversize`：12 已排、1 未排、1 超板；5 步 `plan_context → unplaced_parts → part_context → cut_basis → finish`；`high`；复核单含「待处理」
- `all-placed`：4 已排、0 未排；2 步 `plan_context → finish`；`medium`（利用率 32.2% 触发下限）；复核单四段齐全、不含「待处理」

## Release 资产

| 资产 | 大小 | SHA-256 |
| --- | --- | --- |
| `cut-list-v0.1.3-evidence.zip` | 1,089,053 bytes | `f9ad1b825c26ee81fb89128b3cb55ed634235dac6c449da381f9ad8b657233ab` |
| `cut-list-v0.1.3-evidence.zip.sha256` | 96 bytes | — |

下载后重新计算 SHA-256 与本地包一致。证据包共 32 个文件，31 条清单条目路径、字节和 SHA-256 全部校验通过；内含 `release-metadata.json`、7 张截图、本地/CI 测试与覆盖率、ruff/mypy/uv/Alembic 日志、UI JSON、分支 JSON、Markdown 样张和文档。

- 证据包：https://github.com/wushiyi105-jpg/cut-list/releases/download/v0.1.3/cut-list-v0.1.3-evidence.zip
- 校验文件：https://github.com/wushiyi105-jpg/cut-list/releases/download/v0.1.3/cut-list-v0.1.3-evidence.zip.sha256

## 未验证边界

- UI 与截图使用 `scripts/local_openai_stub.py` 的本地 OpenAI 兼容桩，不是真实语言模型；
- 未使用真实模型 Key，未验证弱网、并发压力和真实第三方模型；
- 未验证实际板材余料、锯台精度、纹向标识、材料瑕疵和车间操作；
- 未验证多用户或云端同步；
- CI 只有 `test` workflow，无 Docker / GHCR。
