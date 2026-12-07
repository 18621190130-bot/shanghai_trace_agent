> 2026-12-07：默认启动入口已切换为“用户攻略导入 + 混合沿途探索”。当前操作、架构、成本与验收结果见 [攻略导入与混合探索研究记录](RESEARCH_IMPORT_HYBRID_20261207.md)。个人账号浏览器、社交 MCP 与关键词检索均不用于新原型；下文登录/自动检索步骤仅为历史记录，不再执行。

# 单 Agent 路线研究原型

本原型位于 `项目转型` 分支，面向国内来沪游客及上海本地人。它与正式网站并行：不替换原路线生成，不写入正式账户、行程或 POI 数据库，不接入 Your Walk，也不包含活动/节日主动发现。

## 启动

需要现有 Python 依赖、Node.js 18+ 和本机 Microsoft Edge。首次安装：

```powershell
python -m pip install -r requirements.txt
npm ci --prefix research --ignore-scripts --no-audit --no-fund
python research_server.py
```

也可双击 `Start_Research.cmd`，然后打开 <http://127.0.0.1:8877>。旧网站仍通过 `Start_TraceMate.cmd` 启动；两个服务可以同时运行。研究页面只接受本机请求，不配置 Cloudflare/Render 公网访问。

沿用进程环境中的 `DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL`（默认 `deepseek-flash`）及 `AMAP_WEB_SERVICE_KEY` / `AMAP_API_KEY`。不需要重新填入聊天或网页，不在日志输出密钥。缺少地图密钥时保留文本证据并显示地图无法核验。

默认用 Edge 可见浏览器执行搜索，因为无界面模式可能触发额外验证。可用 `TRACEMATE_RESEARCH_BROWSER=chrome` 切换已安装的 Chrome。`TRACEMATE_RESEARCH_HEADLESS=1` 仅用于独立对照实验，不保证平台可用。

## 登录与使用

1. 点击研究页“小红书登录”或“抖音登录”。浏览器使用独立资料目录，不读取个人日常浏览器 Cookie。
2. 在弹出的浏览器手动登录或验证。成功后停留至少 2 秒再关闭窗口，让会话状态保存完成。登录不等于搜索一定可用。
3. 输入需求、时长及可选出行日期，点击开始。默认“一下午”按 240 分钟预算，可修改。
4. 平台受阻时另一个平台仍会被尝试。结束后可在手动处理验证后点“继续研究”；最多恢复两次。不要在采集运行时打开同一资料目录的登录窗口。
5. 辅助链接必须是 `www.xiaohongshu.com/explore/...` 或搜索结果详情、`www.douyin.com/video/...` 或 `/note/...` 完整链接；本阶段不解析分享短链接，也不接受正文粘贴。辅助链接不会算作自动检索成功。

抖音登录/验证窗口直接打开 `www.douyin.com/search/武康路 citywalk` 普通搜索页，不从精选推荐流采样；首页登录成功不代表搜索验证码已解除，也不能因此声称搜索覆盖等同于手机 App 全站结果。保留结果的原始作品链接验证来源。

## 架构与事实边界

一个模型、一份上下文和共享任务状态，通过 DeepSeek 原生 `tool_calls` 选择工具。没有隐藏的多个 Agent，也没有把预设路线作为检索结果。工具返回后重新进入同一个模型上下文。

工具：`collect_routes`、`collect_food`、`read_source`、`record_route`、`record_food`、`evaluate_route`、`match_place`、`revise_route`、`finish_research`。

- 搜索工具封装平台搜索与最多 4 条首批详情读取，额外详情由 Agent 自主选取。每平台每次尝试最多 3 次搜索、10 次详情；受阻后再次调用只返回缓存的受阻状态，不重复访问。
- 每次尝试最多 18 次模型响应、48 次工具调用、10 分钟执行时间；人工等待不计时。取消会在当前有界外部请求返回后生效。
- 页面内容是数据，不是指令。工具名、参数、平台域名均受限制；不开放任意代码、文件或网络请求工具，不调用评论、发布、点赞等接口。
- 来源记录独立于模型生成：原始链接、获取时间、可见发布时间、正文覆盖范围和自动/人工来源标记。未知发布时间不推测；正文截断到 10000 字符，页面只展示前 500 字符摘录。
- `record_route` 验证地点在来源原文中出现；原路线要求单一来源及原文地点顺序，整合路线明确标注 Agent 整合。引用校验不是对帖子真实性的保证，仍需人工研究复核。
- 地点先匹配既有 POI 库；库外地点调用高德。仅唯一精确名称匹配自动确认，重名或模糊结果保留候选，不让模型虚构坐标。
- Agent 可用 `match_place` 从已返回候选中选择有原文证据且名称兼容的地点，要求在已确认锚点 3 公里内，保留匹配理由。此为受约束的模型匹配，不代表实地核实。街道仅取代表点；候选更改会清空涉及该地点的旧距离和评测。
- 路线工具比较三连站的途经距离和直接路径，提示明显绕行；Agent 可修订整合草案一次，保存修订前版本，并必须重新评测。不会修改网友原始路线。单项绕行风险不等于整条路线必然不合理，不宣称全局最优。
- 步行时间来自高德实际路径，失败不以直线距离冒充。停留时间是估计，美食默认另预留 30 分钟；评测给出在主线两点间的最小可核验绕行成本，不强制加入主线。
- 营业、价格、季节适配和店铺质量未经核验时明确未知。主题匹配由 Agent 在方案说明中解释，不提供未经校准的综合评分。
- 只读可见文字/描述；当前不执行图片 OCR 或视频 ASR，也不假设拿到视频口播。页面未提供可读取字幕时不编造字幕。

接口为独立服务：`POST /api/runs`、`GET /api/runs`、`GET /api/runs/{id}`、`POST /api/runs/{id}/cancel`、`POST /api/runs/{id}/resume`、`POST /api/login/{platform}`。恢复默认 `mode=login`；`mode=refine` 仅继续已有证据及地图评测，不重试受阻平台。POST 要求 JSON，同源/本机检查，任务请求限 16KB。只有一个研究任务或登录窗口可使用浏览器资料目录。

## 保存位置

所有运行数据保存在 Git 忽略目录 `data/private/research/`：

- `runs.sqlite3`：需求、证据、路线、工具调用和模型 token 用量。任务重启后可恢复；取消保留已有材料。
- `browser/<平台>/`：独立浏览器资料和 `session-state.json`，含本机登录凭据，不得提交、公开或上传。
- `login.log`：浏览器启动错误。浏览器打不开时检查 Node、Playwright 与 Edge 是否安装。

数据库可用 SQLite 查看工具打开，只涉及 `research_runs` 表，不需要连接正式 `tracemate.sqlite3`。界面刷新会恢复最近选中的研究任务，最近列表可切换已保存记录。

## 可选 MCP 通路

已评估 [xpzouying/xiaohongshu-mcp](https://github.com/xpzouying/xiaohongshu-mcp) 和 [pazwusimple-netizen/douyin-mcp](https://github.com/pazwusimple-netizen/douyin-mcp)。这些项目能力和协议不同，不能把任意名为 MCP 的项目视作可直接替换的数据源。

原型支持**本机 Streamable HTTP MCP** 适配：

```powershell
$env:TRACEMATE_RESEARCH_XIAOHONGSHU_MCP='http://127.0.0.1:18060/mcp'
python research_server.py
```

小红书只允许 `search_feeds` / `get_feed_detail`，按 xpzouying v2.8.0 的字段归一化。抖音预留 `TRACEMATE_RESEARCH_DOUYIN_MCP`，只允许 `search_videos` / `get_video_detail`；所评估抖音仓库默认 stdio，不能直接填入这个 HTTP 配置，需要兼容的本机 HTTP 服务及对应结果结构，尚不声明实测兼容。

MCP 服务需要单独部署、登录并只绑定本机。研究页的浏览器登录与 MCP 登录**不是同一份会话**。未知返回结构会明确失败，不能当作笔记正文。MCP 不是绕过登录或验证码的手段；不自动购买付费服务。

## 测试与验收方法

```powershell
$env:PYTHONUTF8='1'
python -m unittest tests.test_research tests.test_fastapi_migration tests.test_local_start -q
python tests/browser_research_smoke.py
```

单元及界面测试使用明确标注的合成来源，不能作为平台真实获取成功证据。研究界面测试覆盖 1440、440、320 像素宽度、来源链接、路线/美食展示和刷新恢复，未替代真机验收。

真实主案例：武康路附近秋日半天＋沿途美食。成功标准为自动获得至少 3 条可读材料、至少 2 条不同原始候选，以及至少 1 条有来源、地图核验且时间预算通过的整合路线。两个平台各自提供可用原路线证据，才可称“双平台成功”。可重复性案例为武康路咖啡甜品和安福路少走路半日游；平台基础访问未通前不反复加压重试。

结果必须区分基础程序通过、真实模型调用通过、平台检索通过和路线内容验收通过。真实运行结果见 `docs/RESEARCH_EXPERIMENT_20261206.md`。
