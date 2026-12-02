# Cut List

**开料图纸。输入板件、板材、锯缝和纹向；按货架规则排布，校验边界、重叠、锯缝与纹向，输出带件号和尺寸的可打印切割图。**

Cut List 面向做柜子、置物架的木工和小工坊。它只解决一个时刻：把一张板，排成能照着锯的图。输入是手里的板件与板材清单，输出是图纸、件号索引、未排清单和可带走的 CSV。

## 真实样例

打开应用可一键填入内置样例。当前种子是两种板材、六种零件、一件顺纹禁转、一件超板；实跑结果为：

- 12 件已排，1 件未排（P5 2600×600 超板）
- 占用 1 张 S1-1，利用率 82.1%，余料 0.53㎡
- 逐对复核 66 对，4 件顺纹均未旋转

落地页、工作台、结果页、打印页、SVG 和 CSV 共用同一份 `run()` 返回值，不是效果图。

## 跑起来

```powershell
uv sync --locked
uv run python -m cut_list web --port 8000
```

打开 `http://127.0.0.1:8000`。数据库默认 `data/cut-list.db`，可用 `CUT_LIST_DB` 覆盖。

## 主流程

1. 在图纸台点「新建排布」，录板件与板材；每行 CSV 带表头。
2. 可选：在 AI 助手贴一段说明，模型只提字段候选；缺失项标「待确认」。
3. 草稿填进原表单，用户确认或修改后提交；排布与校验由确定性规则复算。
4. 结果页看图纸、件号索引、未排清单与校验结果。
5. 可选：点「AI 复核这张图」，先看发送范围，再让模型判断能否开料、解释原因、生成可编辑复核单；复核只读，不改源排布。
6. 打印 A3 横向图纸，每页带全单已排/未排摘要、未排原因和切序；或下载 SVG、CSV、Markdown。
7. 从「方案记录」重新打开；复制参数可再排一版。

板件尺寸可写 `600`、`600mm`、`60cm`，统一换算毫米。`grain=Y` 是顺纹，禁止旋转；`N` 无纹，可旋转。相邻件至少留锯缝。

## 页面

| 页面 | 路径 | 用途 |
| --- | --- | --- |
| 落地页 | `/` | 真实样例图纸、用途、开始入口 |
| 图纸台 | `/app` | 最近一版图纸为主，侧栏未排件与校验 |
| 新建排布 | `/app/plans/new` | 录板件、板材、锯缝；AI 入口 |
| 方案记录 | `/app/plans` | 历史方案，可继续处理 |
| 结果页 | `/app/plans/{id}`（兼容 `/app/records/{id}`） | 图纸、件号索引、导出 |
| 打印页 | `/app/plans/{id}/print` | 每板一页，A3 横向 |
| SVG / CSV / MD | `/app/plans/{id}/drawing.svg`、`/export.csv`、`/export.md` | 实际产物 |
| AI 复核确认 | `/app/plans/{id}/review` | 发送范围确认，不确认不发请求 |
| AI 复核结果 | `/app/reviews/{id}` | 判断、解释、工具轨迹、可编辑复核单 |
| 复核单导出 | `/app/reviews/{id}/export.md` | Markdown，含判断、解释、轨迹和正文 |
| AI 助手 | `/app/assistant` | 说明 → 字段候选 → 回填 |
| 模型设置 | `/app/settings/ai` | 用户自带地址、模型、Key |
| 设置 | `/app/settings` | 本机身份、默认单位、数据位置 |
| 账户 | `/app/me` | 单机身份与最近方案 |
| 帮助 | `/help` | 错误示例、数据位置、恢复 |

## AI 与 Key

- 助手走 OpenAI 兼容 `/chat/completions`，Base URL 需填到 `/v1`。
- 模型只返回字段候选与原文引语；服务端用 Pydantic 校验类型、数量和纹向，缺失字段单独列出。
- 保存模型设置只写本机文件，不发请求；点「测试连接」或主动用助手时才调用用户自己的模型。
- Key 用 Fernet 加密存 `api_key_ciphertext`，页面只显示末四位。旧 `ai.api_key` 明文在读取时自动迁移并删除。
- 加密密钥优先取 `CUT_LIST_SECRET`，否则在本机生成 `data/.settings.key`（0600，已忽略）。
- 模型未配置或鉴权失败、限流、超时、输出不合法时，原说明保留，不用本地规则假装解析，用户继续手填。

真实模型连接需要使用者自己填 Key 后发起，当前标「待用户验证」；仓库和 CI 不含真实 Key，CI 只使用固定样例与模拟响应。

## AI 开料复核

复核只回答一个问题：这张图能不能直接进车间。它不重新排版，也不改源记录。

- **判断**：先由本机重算已排、未排、超板、使用板材和利用率；有未排件或超板至少 `high`，利用率低于 65% 至少 `medium`。
- **解释**：先插入领域层事实，再说明换板、补板、改尺寸或重排的影响；不会把未排件写成已排。
- **生成**：四段式复核单（当前排布、需要先处理、交接给下一班、边界），可编辑、可导出 Markdown。
- **规划**：五个只读工具，最多 5 步；有问题走 `plan_context → unplaced_parts → part_context → cut_basis → finish`，全部排下走 `plan_context → finish`。重复工具、非法参数和工具错误都会记录或停止。

发送前有独立确认页，明确「会发送 / 不会发送」。不会发送模型地址、模型名、Key、设置文件、服务器路径或其他排布记录。复核单保存走 `expected_revision`，旧页面 409 保留输入并回填当前 revision。

## 工程

FastAPI + Jinja + SQLite + SQLAlchemy + Alembic + Pydantic + Typer，Python ≥3.10。分层为 `domain/`、`app/`、`ports/`、`adapters/`、`iface/`；Web 与 CLI 共用 `app/service.execute`。

```powershell
uv run ruff check .
uv run mypy cut_list
uv run pytest
uv run alembic upgrade head
```

## 已知边界

- 单机本地版，无多用户登录、云端同步或在线账号隔离；本版交付范围就是本机。
- 排布是确定性货架算法，不是最优套料；超板与余料不足分开列，不保证全局最优。
- 真实用户试用与收费假设尚未验证；界面截图只证明本机操作，不代替试用记录。
- 旧版记录保留在数据库；没有结构化图纸时页面提示复制参数重排，不删除旧数据。

## 许可

MIT。

## 界面证据

以下为本机实跑、Playwright + Chrome 无头截图的真实页面，不是效果图：

![图纸台 1280](assets/shots/cut-list-workbench-1280.png)

![结果页 390](assets/shots/cut-list-result-390.png)

![图纸台 360](assets/shots/cut-list-workbench-360.png)

- 桌面、平板、手机均跑主流程；截图与打印 PDF 在 `assets/shots/` 与 `assets/`。
- CI 用固定样例覆盖设置保存、草稿回填、模型失败手填、Key 密文和本机交付范围。

## 作者

小米 · GitHub [@wushiyi105-jpg](https://github.com/wushiyi105-jpg) · 17612850106
