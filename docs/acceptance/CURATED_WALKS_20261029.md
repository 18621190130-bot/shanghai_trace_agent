# Curated Walks 与双模式规划验收

## 分支与范围

按用户要求将 `route_setup_refining` 快进合并到 `mobile`（共同提交 `caea2f1`），后续修改全部位于 `mobile`，未修改 `main`、未推送。

移除 Surprise me 的界面、翻译、模式枚举、Schema 字段、主题策略及主题数据、随机 seed、生成分支与 CLI 入口。旧模式请求在 Web 和底层引擎都被拒绝。历史验收报告保留为历史记录，不代表当前功能；原先专测已删除模式的测试已移除，通用坐标、导航、状态等测试迁到剩余模式，新增旧契约拒绝测试。

PC 导航顺序为 Explore the city / Curated walks / Plan a walk / Your walk，尚未生成路线时隐藏 Your walk，首页也提供入口。手机随路线状态使用三项或四项等宽、可换行导航，最小触控高度 48px。精选页桌面左右分栏，手机单列；地点按钮复用原详情卡片。

## 六条路线

共 27 个现有 POI，无站点重复，覆盖全部四区。名称采用有氛围的双语主题，介绍基于现有 `frontend/catalogue-en.json` 和 POI 资料，未添加未收录地点或虚构景点。区块主题不保证营业、展览、门票或可进入私人里弄。

| 主题 | English | 区块 | 有序 POI |
| --- | --- | --- | --- |
| 街角藏着旧时光 | Where the City Keeps Its Stories | 武康–复兴–徐家汇 | p13 → p21 → pz_de47b0cf3e98 → pz_437ddd34f2c1 |
| 书页与双塔之间 | Between Pages and Spires | 武康–复兴–徐家汇 | p33 → p32 → p35 → pz_09b5938601ee |
| 石库门里，时光回响 | Time Between the Stone Gates | 老城厢–新天地–外滩 | p23 → pz_bd40d04c7f5d → p7 → p24 → pz_68957332b418 |
| 园巷入江，古今相望 | From Old Lanes to River Light | 老城厢–新天地–外滩 | p20 → p15 → pz_a74f9e58195a → p14 |
| 循着书页，走进街巷 | In the Footsteps of Words | 虹口文学区 | p16 → pz_a446052910a0 → p4 → p25 → p26 |
| 旧厂生风，江岸有光 | Where Industry Meets the River | 西岸 | p36 → p28 → p29 → p37 → p30 |

每条包含双语简介、逐站一句话介绍、逐段距离/步行时间、总步行及含停留时间、独立图片预留位置、可放大的真实地图截图，末尾展示“更多精选漫游，即将到来”。展示步行数据采集日期，明确说明外观游览、需另购票的园林/展览及开放安排。

## 路线与状态

- `data/curated_walks.json` 是编辑内容，全部站点用现有稳定 ID 引用。
- `src/curated_walks.py` 通过既有引擎校验地点、访问模式与可行性，在编辑顺序下重新计算站间估算，不自动增删精选站点。
- 使用同一 `places_in_mind` 意图与 `TripState` 创建路线，没有第三种生成模式或另一套导航。
- 点击路线后直接进入 Your walk 的 PLANNED 阶段；不伪造 GPS、不自动到达或已游览。继续使用现有 Smart Start、手动到达、完成游览及地图降级。
- ACTIVE 漫游必须由用户确认替换，且校验 trip ID 与 revision；取消、旧 revision、无效路线 ID 都不会覆盖已有路线。
- 刷新后保留精选路线来源；“重新生成”重新载入该精选路线，而非误用空白规划表单。
- 精选展示使用带日期的步行数据快照；启动时通过既有 WalkingRouteService 获取/缓存数据，失败时明确使用估算，核心流程仍可继续。
- 精选列表 API 只返回展示必需的文案和步行指标，不把导航步骤与整段几何重复下载；图片使用懒加载，现有地图实例复用策略不变。

## 图片维护

在 `frontend/assets/curated/` 中添加自己提供的封面图片，然后修改 `data/curated_walks.json` 对应路线的 `cover.src`，例如 `/assets/curated/city-keeps-stories-cover.webp`，同时填写 `cover.alt.en/zh`。现已按用户指定，依次复用已有图片库的武康大楼（首页 architecture 图片）、徐家汇天主教堂、新天地北里、外滩·陈毅广场、鲁迅故居、TANK Shanghai 图片，并填写图片实际地点的中英文替代文本。仍可通过 `src: null` 恢复预留位置。

六张 `*.png` 地图由现有 AMap SDK 控制器渲染后截图，保留地图署名和真实道路标签，不是示意路线冒充底图。几何与步行数据位于 `data/curated_walking.json`。编辑站点后需重新采集：

```powershell
python scripts/capture_curated_maps.py
```

需要本地既有地图凭据及 Playwright；不把凭据写入文件。截图失败后可用 `--reuse` 复用 `.runtime/curated-walking-capture.json` 中已获取的数据。改变 POI 顺序或坐标时，过期快照不会用于精选页。

## 验证

- 前端 Node 测试：50 项通过。
- 两模式实际引擎浏览器流程：1440 / 440 / 320，中英文、自然语言澄清、跨区确认、搜索/详情/Add 分离、错误恢复通过。
- 精选浏览器：1440 / 1024 / 440 / 320，六条精确站点顺序、四区覆盖、六张图片解码、双语溢出、详情卡、页面切换状态、取消与确认替换通过。
- 手机漫游浏览器回归：320 / 390 / 430 / 760、横屏、拖动与键盘调整 Bottom Sheet、地图实例/导航/顺序保留、到达和已游览分离、定位拒绝/超时/粗略/远离、地图 SDK 超时降级通过。
- 真实 API：六条路线的 21 段步行数据全部 AVAILABLE；实际 SDK 英文底图截图完成。
- 最终 Python 回归结果见本记录末尾。

真实手机：用户设备为 iPhone 17 Pro Max。新版真机验收已发出，浏览器名称、主题/排版反馈及真机操作结果仍待用户反馈；浏览器尺寸测试不等同真机验收。

最终结果：`python -m unittest discover -s tests -t . -p 'test_*.py' -q` 共 1012 项，1006 项通过、6 项按原有条件跳过。首次全量运行发现历史冻结引擎哈希未包含本次授权删除的两处模式分支，现仅对这两处差异做历史基线归一化，仍保护其余引擎代码与 POI 原始数据；最终完整回归已通过。精选浏览器另验证刷新后重新生成保持来源与顺序。

最终公网验证：`https://islamic-internal-relatively-affiliate.trycloudflare.com/#curated`。实际桌面浏览器通过公网选择首条精选路线，验证 PLANNED 状态、四站顺序与来源 ID、AVAILABLE 步行数据、真实 AMap SDK 底图；440px 视口无横向溢出。临时域名随隧道进程变化，当前状态以 `.runtime/mobile-preview/preview.json` 为准。


封面与导航后续修订：仅修改已有图片映射和导航呈现。6 项精选契约测试通过；浏览器在 1440 / 1024 / 440 / 320 宽度验证六张封面解码、无横向溢出、生成前导航三项/生成后四项，以及原有精选流程通过。未重跑整套历史回归或真实地图 API。
