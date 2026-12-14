# TraceMate 沪迹 · 上海，不止一种走法

**[打开 TraceMate ↗](https://tracemate.onrender.com/)**　·　[规划漫游](https://tracemate.onrender.com/#plan)　·　[节点图鉴](https://tracemate.onrender.com/#explore)　·　[AGPL-3.0](LICENSE)

收藏了一篇武康路攻略，到了街口，却还在笔记和地图之间来回切换？把攻略交给 TraceMate。它会把店名、门牌和街道串成一条步行路线。走到一半想喝杯咖啡，也可以随时请「小迹」帮你改道。

TraceMate 是一款中英双语的上海城市漫游 Web 应用。手机浏览器打开就能用，游客也可以规划路线、开始漫游和收藏地点。

## 今天从哪里出发？

<table>
  <tr>
    <th width="33%">首页 · 精选漫游</th>
    <th width="34%">此刻上海</th>
    <th width="33%">跟着攻略走</th>
  </tr>
  <tr>
    <td valign="top"><a href="docs/screenshots/home.jpg"><img src="docs/screenshots/home.jpg" width="100%" alt="沪迹首页的上海街景照片和规划漫游入口"></a></td>
    <td valign="top"><a href="docs/screenshots/now.jpg"><img src="docs/screenshots/now.jpg" width="100%" alt="外滩源圣诞夜色路线的开放日期、距离和游览时长"></a></td>
    <td valign="top"><a href="docs/screenshots/guide.jpg"><img src="docs/screenshots/guide.jpg" width="100%" alt="三种规划方式和小红书攻略导入框"></a></td>
  </tr>
</table>

**想找点灵感**，可以从六条精选漫游里挑一个街区，或翻看「此刻上海」的市集、展览和时令风景。活动卡片会列出开放日期和建议游览时长。截图中的活动仅作示例。

**已经有了想法**，可以用三种方式规划路线。

| 规划方式 | 怎么用 |
| --- | --- |
| **跟着攻略走 · Make it mine** | 粘贴小红书分享链接、攻略正文或上传截图。系统按攻略顺序提取地点，匹配门牌和路口，核对步行路径。 |
| **按兴趣规划** | 说说你喜欢的建筑、艺术或街区生活，以及有多少时间，生成一条适合今天的路线。 |
| **选地点规划** | 从节点图鉴挑出想去的地方，把它们串成一次漫游。 |

出发前，在路线预览里查看地图、站点顺序和预计步行时间，勾选沿途想发现的事物，或用一句话调整行程。

## 走到一半，也可以改变主意

<table>
  <tr>
    <th width="50%">沿途发现</th>
    <th width="50%">小迹 · Mate</th>
  </tr>
  <tr>
    <td valign="top" align="center"><a href="docs/screenshots/discovery.jpg"><img src="docs/screenshots/discovery.jpg" width="320" alt="模拟漫游中，地图用绿色虚线标出餐厅支线，并提示多走 11 分钟"></a></td>
    <td valign="top" align="center"><a href="docs/screenshots/mate.jpg"><img src="docs/screenshots/mate.jpg" width="320" alt="小迹给出在武康路之前加一站商场的路线预览"></a></td>
  </tr>
</table>

- **跟着地图走**。先从当前位置前往起点。开始漫游后，地图跟随定位，随时显示下一站、剩余距离和已步行时间。
- **顺路去看看**。附近有符合兴趣的小店时，推荐卡会告诉你多走多久。可以绕过去再回到主线，也可以稍后在小迹的「发现记录」里查看。
- **让小迹帮忙改道**。比如问一句「去武康路之前，能找个商场逛逛吗？」小迹会给出备选地点和调整后的路线，等你确认再生效。
- **把喜欢的地方留下来**。在「我的」里继续未走完的路线、回看漫游记录和收藏。用邮箱验证码登录后，可以跨设备查看。

## 本地运行


自行部署可参考 [Render 部署说明](docs/RENDER_DEPLOYMENT.md) 和 [账号与保存说明](docs/ACCOUNT_STORAGE.md)。

Windows 下双击根目录 **Start_TraceMate.cmd**，网站就绪后自动打开浏览器。需要 Python 3.10 或以上，首次运行先执行 `python -m pip install -r requirements.txt`。使用期间保留启动窗口，按 Ctrl+C 停止。

```console
python start_local.py
python start_local.py --standard
```

默认网址为 http://127.0.0.1:8765/；端口占用时自动选择其它端口，以窗口显示的网址为准。`--standard` 关闭开发者位置模拟。更多参数见[本地启动说明](docs/LOCAL_START.md)。

## 配置

请通过环境变量配置所需服务，勿将密钥提交到仓库。

| 变量 | 用途 |
| --- | --- |
| `DEEPSEEK_API_KEY` | 自然语言规划与路线调整 |
| `JUSTONEAPI_TOKEN` | 导入小红书分享链接，令牌仅在服务端配置 |
| `DEEPSEEK_MODEL` | 可选模型设置 |
| `AMAP_WEB_SERVICE_KEY` | 高德 Web Service；本地网站兼容已有 `AMAP_API_KEY` |
| `AMAP_JS_API_KEY` | 高德 JavaScript 地图 |
| `AMAP_JS_SECURITY_CODE` | 地图安全代理配置，保留在后端 |

`.env.example` 是空值模板，程序不会自动加载 `.env`。可用 `python start_local.py --offline` 检查离线页面，但这不验证真实接口可用性。

## 代码与文档

<details>
<summary>展开目录、开发测试与维护说明</summary>

### 目录

| 位置 | 内容 |
| --- | --- |
| `src/` | 规划、旅程状态、重规划、Provider 与 Web 业务逻辑 |
| `frontend/` | HTML、CSS、JavaScript，以及网站实际使用的图片与文案 |
| `data/` | 生产 POI、身份映射、空间配置、图片清单及历史数据证据 |
| `tests/` | Python 测试 |
| `frontend/tests/` | 前端测试 |
| `tools/demos/` | CLI 演示入口，保留历史验证用途 |
| `tools/evaluation/` | 自然语言动作评估工具 |
| `scripts/` | 审核、图片导入、数据处理、浏览器检查和阶段导出脚本 |
| `examples/` | 演示输入、测试证据、审核文件与历史验收产物 |
| `materials/` | 本机原始照片、Word 文案与设计参考；仅提交目录说明 |
| `docs/` | 使用说明、接口约定、阶段历史和整理记录 |

运行代码、生产数据和已发布的页面资源保持原路径。原始素材与网页资源是两套文件；只改 `materials/` 不会自动更新网站。见[素材说明](materials/README.md)及[内容填写指南](frontend/CONTENT_GUIDE.md)。

### 开发与测试

前端使用原生 JavaScript ES Modules，后端使用 FastAPI + Uvicorn（单 worker），保留既有业务模块和 SQLite。开发测试先执行 `python -m pip install -r requirements-dev.txt`。迁移与并发设计见 [FastAPI 迁移说明](docs/FASTAPI_MIGRATION.md)。

开发期间优先运行与改动相关的测试。

```console
python -m unittest tests.test_form_supplement tests.test_web_frontend_api tests.test_web_arrival
node --test frontend/tests/*.test.js
```

前端测试需要 Node.js；普通网站运行不需要 Node.js。完整历史回归仅在阶段稳定、准备验收或冻结时运行。实时 API 测试需要单独决定，不作为每次整理或补图的默认步骤。测试政策见 [AGENTS.md](AGENTS.md)。

### 文档与工具

- [文档索引](docs/INDEX.md)
- [CLI 工具用法](tools/README.md)
- [维护脚本说明](scripts/README.md)
- [目录整理记录](docs/maintenance/ORGANIZATION_20261017.md)
- [手机端交接记录（历史）](docs/acceptance/MAIN_MOBILE_HANDOFF_20261026.md)
- [Smart Start 实施记录](docs/maintenance/SMART_START_UNIFIED_GUIDANCE.md)
- [Smart Start 旧撤回记录（历史）](docs/maintenance/SMART_START_ROLLBACK.md)
- [第三方素材与服务说明](THIRD_PARTY_NOTICES.md)

### Git 提交范围

原始素材 `materials/` 仅保留目录说明；照片、Word 文案和设计参考不上传。已导入的 `frontend/assets/`、`frontend/content.json` 和生产数据正常提交，克隆后无需原始素材即可运行网站。重新导入素材时需自行补齐本机原文件。

流水线缓存、检查点、历史 ZIP、自动化测试截图和常见测试日志仅保留本机。历史报告提及的这些产物可能不包含在克隆中；依赖冻结 ZIP 的历史审计脚本需要另行提供原归档。人工审核、测试输入、Schema 和基线 JSON 保留，不整体忽略 `data/` 或 `examples/`。

</details>

## 开源许可

TraceMate 项目代码采用 [GNU Affero General Public License v3.0（AGPL-3.0）](LICENSE)。第三方代码、地图、照片及其他素材的权利归各自权利人所有，相关说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
