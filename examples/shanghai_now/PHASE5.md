# Shanghai Now · Render 运维与验收

本次仅交付本地版本。未推送，未替换线上服务，也未创建计费资源。建议先灰度观察日志，再对外推广。

## 12 月 13 日复验

[复验报告](phase5_20261213.html) · [分阶段台账与脱敏路线](phase5_20261213.json)

空库单次周更发布 1 条。两次程序修订后从隔离副本继续验证，累计 2 条，模型用量达到上限。未证明可稳定达到 3–5 条。日审在另一个含首发数据的库中完成，6 条复核通过，首页去重展示 5 条。未在 Render 运行。

正式 weekly 按每轮剩余缺口重排候选，每个名称最多两轮，总计最多十轮。只缺宣传亮点时省略相关文案，入场要求、时间、地点、步行及主题质量仍须核验。日志中 events.repair_rounds 和 repaired 反映活动补查，不含独立时令查询。extraction_issues 记录模型格式及预算问题。

部署后先核对 Web 和 Cron 在同一提交，再检查 Web 的 daily 和 weekly 周期、status、retry、home_count 与 below_target。触发返回 202 只表示接收。即使 complete，below_target 为 true 也说明首页少于三条。先看候选、证据缺口和地图淘汰原因。budget_exhausted 不会自动重开，切勿清除台账以重复计费。预期次日有新的 daily 记录，周一有新的 weekly 记录，非到期时段重复触发不应增加调用。现行活动证据自最后核验成功起有效 7 天。

## 12 月 12 日验收结论

[本地 HTML](phase5_20261212.html) · [脱敏 JSON 与路径](phase5_20261212.json) · [独立 Cron 模板](render-cron.yaml) · [Web 配置](../../render.yaml)

2026-12-12 上海时间，用新建隔离库启动 weekly，禁用首发数据。检索窗口为 12 月 12 日至 25 日。没有外部提供的活动链接、人工摘录或路线答案。两项活动通过资料核验，音乐谷 1 条入库并发布。声音剧场未通过地点或入口核验，时令候选无法确认一致的开放安排。音乐谷路线四站共 1.349 km，步行 18 分钟，总体验约 163 分钟，评分 84.94，配有两张高德地点照片，未获得三张以上活动现场照片。未实测所有图片在外网长期可用性。

**3–5 条目标未达成。** 首轮没有路线。开发期间在同一份检查点上修正补查优先级、道路列举误判及草案格式，人工重新开放了原标为完成的失败阶段。共领取五次，包括一次缺失导入失败。累计预算未清零。最终实现会将草案输出错误记为可重试，已完成任务不会被 resume 重开。结果证明各阶段可以串联，尚未证明最终版本从空库一次无人干预达到目标。未另开第二轮付费实测。已核验当时的首页 HTTP 返回与 48 小时不续证后的下架。跨日、跨周、取消、时段变化、签名、恢复及发布回滚使用隔离测试，未在 Render 生产运行。

## 调用链和约束

- Cron 每小时只向 Web 发空体 POST /internal/shanghai-now/tick。服务校验 HMAC-SHA256、时间偏差不超过 300 秒、SQLite 一次性 nonce。禁用时返回 404，鉴权失败 403，重复 409。202 accepted 或 busy 只表示收件。独立后台线程使用 Web 磁盘上的同一库及独立连接。只有 Web 拥有用户、地图和模型密钥。
- src/shanghai_now_schedule.py 的 Schedule.tick 以 Asia/Shanghai 的自然日及 ISO 周为键。每天 02:00 复核，周一 03:00 更新，分别是 UTC 前一天 18:00、周日 19:00。Cron 只配置 UTC 的 `0 * * * *`。首次启用且没有正式运行记录时立即 bootstrap。后续启动检查当前周期，在首个到期触发补跑，不追溯重建往期周报。
- 每日 Run.daily → inspect_route → successful_review → Experiment.review。复读正文引文并查变更公告，正常情况不生成路线。证据变化后尝试重提取并验证开放规则，重算体验窗口。明确相关官方取消下架，无法排除的变更暂停。场所变动待周任务重新发现和核验，未重新匹配前不恢复。失败保留上次可信记录，到期即失效。临近观赏期末定向补查同区域新实况，旧报道不能续期。过期超过 30 天归档，尊重人工暂停、取消和归档。
- 每周 Run.weekly → current_seasons / Experiment.probe、collect → event_gaps、recover_candidates → generate → PlacePool、propose、validate_draft → review → report_bundles、background_photos → save → publish_ranked。自建库和高德、Agent、验证器共用。活动锚点可在途中，时令须有独立城市节点。时段、路径、双语与配图作为自动准入条件。重新生成时使用稳定路线 ID 和版本。不同场次按日期、地点及 session 区分，同期证据互相矛盾时从严拒绝。
- 评分为 0.30T + 0.30W + 0.25A + 0.15E，W 结合实测路径，W 和 A 均至少 60。近 14 天多个独立可信发布方的活动报道作为关注度代理，去除重复标题与同站子域。优先生成高关注候选，在 6 分内优先热度，再考虑主题份额和街区。无社交平台实时热度数据，未指定任何固定活动优先。
- 合格备选也置为 published，以便实时补位。GET /api/shanghai-now 每次通过 ShanghaiNow.catalogue 与 availability 过滤，活动最后成功核验满 168 小时、活动结束、暂停、取消或无可达时段均不展示。每日审核频率不变，确认取消立即下架。时令观测日按上海日期计作第 1 天，最迟第 8 天零点失效，来源给出的更短窗口优先。复读旧报道不能延长观赏窗口。diverse_routes 选择最多六条，馆展至多两条，有可用时令保留一条，同锚点且站点集合重合度至少 80% 去重。历史版本和已发布记录仍可引用。首页不会联网搜索。
- 新增 work、holds、nonce 辅助表，不重建账号、收藏、漫游或原有五张 Shanghai Now 表。SQLite 短事务和执行令牌保护发布。租约 5 分钟，心跳每 30 秒，同一库一次一个正式任务。按 1、3、6 小时退避，下一次整点触发时检查。每日按路线恢复。网络调用先预记，异常中断计入预算，尚未完整落盘的阶段可能重做。保留已完成阶段与累计用量，14 天后清理旧原始检查点，保存运行摘要和路线历史。关注磁盘余量。
- 共享软/硬预算为 Search 20/40、Fetch 40/80、模型 15/30、高德 100/200。软限以上需注明补证或核验原因。阶段统计中包含 HTTP 回退和配图抓取。未计费或账单未知项不能按零费用理解。complete 表示任务结束，发布数仍可能不足。partial、failed 查 retry_at，budget_exhausted 核对耗尽类别及已入库结果。

## Dashboard 上线顺序

1. 在 Dashboard 记下当前部署 SHA、分支、环境变量名和磁盘用量。手动将审核后的本地提交发布到所选分支，确认 Web 和 Cron 均使用同一已推送版本。保持原 Web 服务、Singapore、单实例、持久化磁盘挂载 /var/data。不要另建空磁盘代替旧盘。
2. 在原 Web Shell 核对 TRACEMATE_DB_PATH。低流量时运行下方一致性备份，避免直接复制运行中的 WAL 文件。先确认磁盘足够，再将副本安全保存到独立位置。两库分别一致，若需同一业务时点请先停写。

```sh
python - <<'PY'
import os, sqlite3, datetime, pathlib, contextlib
db = pathlib.Path(os.environ["TRACEMATE_DB_PATH"])
assert db.is_file()
stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
for src in (db, db.with_name("make_it_mine.sqlite3")):
    if not src.exists():
        print("absent", src)
        continue
    target = src.with_name(src.name + "." + stamp + ".bak")
    assert not target.exists()
    with contextlib.closing(sqlite3.connect(src.as_uri()+"?mode=ro", uri=True)) as a, contextlib.closing(sqlite3.connect(target)) as b:
        a.backup(b)
        assert b.execute("pragma integrity_check").fetchone()[0] == "ok"
    print(target)
PY
```

3. Web 使用 Python，Build `pip install -r requirements.txt`，Start `python -u web_server.py --host 0.0.0.0`，健康检查 /healthz。设置 TRACEMATE_DB_PATH=/var/data/tracemate.sqlite3、TZ=Asia/Shanghai、DEEPSEEK_MODEL=deepseek-flash。保留 DEEPSEEK_API_KEY、AMAP_WEB_SERVICE_KEY、AMAP_JS_API_KEY、AMAP_JS_SECURITY_CODE 及现有邮件、账号配置。先让 SHANGHAI_NOW_ENABLED 和 SHANGHAI_NOW_AUTO_PUBLISH 都为 false。在安全的本机终端用 `python -c "import secrets; print(secrets.token_hex(32))"` 生成 SHANGHAI_NOW_CRON_SECRET，只录入 Web 与 Cron 的私密变量。
4. 部署后检查 /healthz、登录、旧收藏、历史、三种模式、/api/shanghai-now。历史首发快照过期后允许首页为空。只新增缺失首发 ID，避免重新导入覆盖。确认库兼容后将两个开关都设置为 true 并重新部署。首次启动自动复核与更新。只想先看草稿时仅启用 ENABLED，确认后开启 AUTO_PUBLISH。已成功周期不会重跑，合格草稿将在下次正式任务发布。关闭 ENABLED 只停止自动调度，首页仍执行有效性检查。
5. 新建一个 Python Cron Job，按 render-cron.yaml 填写。与 Web 同仓库、分支和 Root Directory，Build `python --version`，Command `python scripts/trigger_shanghai_now.py`。仅配置 TRACEMATE_SERVICE_URL 为 Web 的实际 https:// 服务根地址（使用 Render 的 onrender.com 域名，不带路径或跳转）及完全相同的 SHANGHAI_NOW_CRON_SECRET。无需挂盘、安装项目依赖或配置其他 Key。手动触发一次，确认 Cron 日志返回 accepted 或 busy，随后核对 Web 日志和 status。下一日、下一周按上海时区复查真实运行记录和首页补位。
6. 回滚时先暂停 Cron，关闭两个开关，等待当前任务结束或停机，再回滚 Web 至原 SHA。新表是增量添加，优先保留当前库。仅在数据损坏并确认备份后时间段的新增用户数据可能丢失时，才停写、备份故障现场并通过 SQLite backup 恢复两库，校验完整性后恢复流量。不要在运行中直接替换主库文件。

## 手动运维

在 Web Shell 使用 `python scripts/update_shanghai_now.py status` 查看计划时刻、状态、阶段调用、错误、重试及已发布 ID。将 status 换成 list 查看每条状态。tick 检查到期任务，daily 和 weekly 指定当前周期，bootstrap 按日再周执行，resume 忽略退避恢复当前未完成周期。手动命令可在关闭自动触发时执行，发布仍受 AUTO_PUBLISH 控制。旧 discover、review [ID]、publish [ID]、pause ID、cancel ID、archive ID、import FILE 保留用于人工管理，旧命令有独立记录，勿与正式任务并行或用于 Cron。人工发布前自行检查证据和配图。

隔离复现实验仅在明确允许新支出时执行。使用全新路径，手动设置 SHANGHAI_NOW_AUTO_PUBLISH=true，运行 `python scripts/update_shanghai_now.py --db /tmp/test-new.sqlite3 --empty weekly`。同一库续跑用 --db 指向原库并选 resume，不重复使用 --empty。不要对空资料库执行默认首发初始化命令。

## 成本

本轮 25 次搜索、42 次抓取（含 1 次公开网页）、26 次模型、9 次高德。输入 162084 tokens，输出 31747。按峰时单价，已知 DeepSeek 费用估算 $0.117406，高德和实际账单未知。每月 4–5 轮同等更新约 $0.47–0.59。每日按 5–10 条、每条一次搜索和 1–3 次正文抓取，30 天约 $0.23–0.90，另计变更处理与重试。Cron 每月最低 $1。原 Web 与磁盘无需扩容的前提下，基线约 $1.70–2.49/月，建议预留 $4/月加高德。未测 Render 实际资源占用，不能保证无需扩容。

[Render Cron 计费与 UTC](https://render.com/docs/cronjobs) · [磁盘限制](https://render.com/docs/disks) · [DeepSeek 价格](https://api-docs.deepseek.com/quick_start/pricing/)
