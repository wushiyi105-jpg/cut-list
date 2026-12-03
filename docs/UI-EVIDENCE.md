# UI 证据

## v0.1.3 AI 开料复核

7 张真实 Edge 截图，由 `scripts/capture_review_v013.py` 通过 Playwright 驱动本机 Edge 截取；1280 / 390 均检查 `document.documentElement.scrollWidth <= clientWidth`。UI JSON 35 项布尔检查全 true。

记录 `review-f17c5a9f9d` 是 0.1.3 新代码的样例实跑；截图中的保存、409、恢复都是实际 HTTP 请求，不是静态拼接。

| 文件 | 视口 | 页面 |
| --- | --- | --- |
| `assets/shots/cut-list-v0.1.3-record-1280.png` | 1280×900 | 结果页，右上角「AI 复核这张图」 |
| `assets/shots/cut-list-v0.1.3-consent-1280.png` | 1280×900 | 发送范围确认页，会发送 / 不会发送两栏 |
| `assets/shots/cut-list-v0.1.3-review-1280.png` | 1280×900 | 复核结果，high、5 步轨迹、可编辑复核单 |
| `assets/shots/cut-list-v0.1.3-review-saved-1280.png` | 1280×900 | 保存后，revision 2 |
| `assets/shots/cut-list-v0.1.3-review-conflict-409-1280.png` | 1280×900 | 旧页面 409，保留「旧页面这次编辑不能丢」，revision 3 |
| `assets/shots/cut-list-v0.1.3-review-recovered-1280.png` | 1280×900 | 冲突恢复后保存成功 |
| `assets/shots/cut-list-v0.1.3-review-390.png` | 390×844 | 手机复核页，单列，无横向溢出 |

## v0.1.2

本仓 11 张真实浏览器截图与 1 页 A3 PDF，均由 Playwright 驱动本机 Chrome、按 CSS 视口尺寸截取。记录 `31a18cfebe6e` 是 0.1.2 新代码的样例实跑；打印 PDF 含全单未排摘要与切序。

| 文件 | 视口 | 页面 |
| --- | --- | --- |
| `assets/shots/cut-list-landing-1280.png` | 1280×900 | 落地页，真实样例图纸 |
| `assets/shots/cut-list-workbench-1280.png` | 1280×900 | 图纸台，最近一版图纸 |
| `assets/shots/cut-list-workbench-768.png` | 768×900 | 图纸台，平板 |
| `assets/shots/cut-list-workbench-390.png` | 390×900 | 图纸台，手机 |
| `assets/shots/cut-list-workbench-360.png` | 360×900 | 图纸台，手机窄屏 |
| `assets/shots/cut-list-new-1280.png` | 1280×900 | 新建排布，样例预填 |
| `assets/shots/cut-list-result-1280.png` | 1280×900 | 结果页，选中 P3-01 |
| `assets/shots/cut-list-result-390.png` | 390×900 | 结果页，选中 P1-01 |
| `assets/shots/cut-list-settings-390.png` | 390×900 | 模型设置，Key 掩码与已验证 |
| `assets/shots/cut-list-assistant-1280.png` | 1280×900 | AI 助手，固定模拟响应草稿 |
| `assets/cut-list-drawing.pdf` | A3 横向 | 打印页导出的真实 PDF |

## 已核对

- 桌面图纸台：最近一版图纸占主列，未排 P5-01、校验、最近方案在侧栏；主按钮 46–48px。
- 360 / 390：`document.documentElement.scrollWidth` 分别等于 360 / 390，页面无横向溢出；图纸容器内部横向拖动，件号索引仍可点选。
- 360 / 390：可见的 `.btn` 与 `button` 均不低于 44px；状态同时有文字与颜色。
- 结果页点 SVG 件号后，选中卡片显示 `P3-01 / 1200×500 / 纹向 Y / 旋转 否 / S1-1 X0 Y0`；点索引同样生效。
- A3 PDF 一页含全单「已排 12 / 未排 1」、超板原因、12 行切序与尺寸表、页脚，无裁掉末行。
- 模型设置保存 303 后刷新仍为「已保存」「已验证」，页面只显示 `••••1234`；本地 `data/settings.json` 不含明文 Key。
- 助手截图使用 `mock-cut-list` 本地固定响应，界面已注明；真实模型连接待用户自配 Key 验证。

## 未覆盖

- 真实用户试用、真实第三方模型连接、弱网、手机软键盘展开仍需实测。
- Safari / Firefox 未截图；CI 仅覆盖规则、设置、草稿与导出路径。

## 真实路由截图（D5）

- 截图不是离线模板渲染：同提交启动 uvicorn，SQLite 中创建真实暂停任务，Playwright 访问 `/app/review-tasks/{task_id}`。
- 宽度：1280 / 768 / 390 / 360；证据 JSON 同时记录取消 POST、恢复 POST 与完成态页面检查。
