# Shanghai Now 此刻上海

在仓库根目录运行。脚本使用现有 `DEEPSEEK_API_KEY` 和 `AMAP_WEB_SERVICE_KEY`，本机高德配置也支持 `AMAP_API_KEY`。

## Phase 3–4 产品入口

正常启动 TraceMate 即可查看首页。首次打开产品数据库时，`data/shanghai_now_launch.json` 的五条复核路线会写入现有 SQLite。路线证据、活动或时令锚点、地点、各版路径和发布时间保留在独立表中。旧记录和收藏使用稳定路线 ID。

首页每次读取时按上海时间检查活动日期、证据有效期和可体验时段。已发布路线的证据须在最近两天内复核，时令观赏上限同时遵循观测日起七个自然日。资料暂时读取失败时保留上一次核验日期，直到证据到期；来源明确变更时暂停推荐。

```powershell
python scripts/update_shanghai_now.py list
python scripts/update_shanghai_now.py discover
python scripts/update_shanghai_now.py review
python scripts/update_shanghai_now.py review guilin-park-autumn-colour-2026
python scripts/update_shanghai_now.py publish
python scripts/update_shanghai_now.py pause guilin-park-autumn-colour-2026
```

`discover` 按上海时间周去重，生成未来 14 天的新候选草稿。`review` 按日去重，附路线 ID 可单独核对。`publish` 按分数和主题增量发布，也可指定一条路线。`pause`、`cancel` 和 `archive` 停止推荐并保留记录。`--db` 可在子命令前指定独立数据库，方便演练。进入路线详情和预览只读本地数据，调整路线时继续使用原有地图校验。Render 调度与完整无人值守验收属于 Phase 5。

## Phase 2.5 自主实验

```powershell
python scripts/run_shanghai_now.py autonomous --output-dir .runtime/shanghai_now/phase25
python scripts/run_shanghai_now.py replay --input .runtime/shanghai_now/phase25/evidence.json
```

自主入口从空资料开始，拒绝 `--materials`。它从长期维护的可信发布者和官方入口生成检索词，根据缺失或冲突字段补查，记录每轮采用的证据。只生成外滩源和一个通过核验的时令主题，西岸「计算万千世界」只核验证据。实况须对应具体地点和近七日观察，开放和闭园规则按日计算。时令锚点单独保存在 `seasonal_anchors`。

搜索、抓取、模型和高德分别以 15、30、15、60 次为整个实验的硬上限，包括失败与重试。可用 `autonomous --input` 当天接续同一轮生成的 Phase 2.5 快照，沿用原调用台账。重放不使用网络。多主题排序参考 40%、30%、30%，展示 3–6 条时最多两条馆内展览，并为合格时令路线留一席。

[2026-12-11 Phase 2.5 验收记录](acceptance_phase25_20261211.json)汇总同一轮自主检索及续跑的两个路线、三个案例与累计成本。桂林公园路线为园内短线；报告分别列出高德步行和建议停留。

## Phase 1–2 带材料实验

```powershell
python scripts/run_shanghai_now.py probe
python scripts/run_shanghai_now.py run --date 2026-12-11 --materials examples/shanghai_now/sources_20261211.json --output-dir .runtime/shanghai_now/first
```

缺省基准日是上海的当天。搜索窗口有 14 个自然日，含基准日。2026 年 12 月的材料是本次验收使用的公开链接及地图搜索提示。日后的实验可直接运行，或提供当期材料。

[2026-12-11 验收记录](acceptance_20261211.json)汇总实测路线、来源、调用量和费用。验收重放得到相同的四条路线、分段距离、用时和评分。

需要分阶段复核时，可以从采集报告继续生成路线。验收中发现少数模型提取的日型和来源缺失，用馆方和票务正文补齐后，仍由同一套准入规则核对。

```powershell
python scripts/run_shanghai_now.py collect --date 2026-12-11 --materials examples/shanghai_now/sources_20261211.json --output-dir .runtime/shanghai_now/collection
python scripts/run_shanghai_now.py generate --input .runtime/shanghai_now/collection/evidence.json --materials examples/shanghai_now/reviewed_20261211.json --output-dir .runtime/shanghai_now/candidate
python scripts/run_shanghai_now.py replay --input .runtime/shanghai_now/candidate/evidence.json --output-dir .runtime/shanghai_now/replay
```

- `report.html` 可在本地打开，显示路线节点、实测步行、逐日出发安排、票务、来源、评分和待核验项。`report.json` 同时提供独立 Event、Place 和 GCJ02 步行路径，以及每阶段调用台账。
- `evidence.json` 是本地重放输入，含当时的来源正文、归一化地图证据和模型提交的结构化草案。重放使用已保存的日期和资料，发出 0 个 API 请求。默认输出位置为 Git 忽略的 `.runtime/shanghai_now/`。
- `--materials` 支持按 `groups` 导入公开链接、地图关键词和体验提示。网页无法读取时，可用同一天已人工查看的 `excerpt` 与带时区的 `read_at` 提供短摘录。`reviewed_claims` 可提交人工核对字段，每个关键字段仍须引用确实存在的正文。发布者按来源登记表认定，新增场馆或主办方时可在代码中更新登记表。
- 每轮软预算为搜索 20、抓取 40、模型 15、高德 100，硬上限为两倍。分阶段生成沿用采集台账。继续同一轮时，可从上一次证据快照重新验证已获得的地图和候选资料。费用是官方计价估算，实际账单与无法取得的高德费用标为未知。

路线准入要求活动事实、开放时段和全部步行段有依据。路径含轮渡或其他换乘时淘汰。总体验包含预计停留，排队时长未知。路线上可达的外部景观独立于场馆营业，活动区域内部的未实测距离不计入步行。评分保留 T、W、A、E 的依据，W 同时参考高德距离和体验时长。遇到过期、冲突或缺失材料会保留明确的未入选原因。

```powershell
python -m pytest -q tests/test_shanghai_now_autonomous.py tests/test_shanghai_now.py tests/test_wukang_guide_regression.py
```
