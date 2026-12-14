# Render Starter 部署

本项目是同一个 FastAPI/Uvicorn Web Service：同时提供网页、API 和 SQLite 账号/行程存储。无需单独部署前端，也不需要 Cloudflare Tunnel。部署配置见根目录 `render.yaml`。

## 1. 同步 GitHub

将当前项目（含 `render.yaml`、`.python-version`、`frontend/assets`、`data` 中已跟踪的 POI 数据、`src` 和脚本）同步到你准备部署的 GitHub 分支。不要上传 `data/private`、本地邮箱配置、数据库、`.env`、`.runtime` 或 API 密钥；它们已经被 Git 忽略。

推荐让 `web_server.py` 和 `render.yaml` 直接位于 GitHub 仓库根目录。如果 GitHub 仓库包含外层文件夹，创建服务时将 Root Directory 设置为 `shanghai_trace_agent`；使用 Blueprint 时需将 YAML 的 `rootDir: shanghai_trace_agent` 加在服务定义下，并在创建 Blueprint 时选择该 YAML 的实际路径。

## 2. 创建服务（推荐 Blueprint）

Render → New → Blueprint → 连接 GitHub 仓库 → 选择刚同步的分支及 `render.yaml` → 核对配置并填写密钥 → Deploy。

配置为 Python 原生运行环境、Starter 实例、新加坡区域、一个实例、1 GB 持久磁盘。磁盘是额外的存储计费项目；确认 Render 创建页面显示的费用后由你创建。部署与后续 GitHub 同步由你操作，本次代码修改不会创建付费服务。

如果选择 New → Web Service 手动创建，需要自行填写所有配置（普通 Web Service 不会自动应用 YAML）：

| 项目 | 值 |
| --- | --- |
| Runtime | Python 3 |
| Instance Type | Starter |
| Region | Singapore |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `python -u web_server.py --host 0.0.0.0` |
| Health Check Path | `/healthz` |
| Disk mount path | `/var/data` |
| Disk size | 1 GB，可后续增加 |
| 环境变量 `TRACEMATE_DB_PATH` | `/var/data/tracemate.sqlite3` |

Python 版本由 `.python-version` 选择 3.13 系列。构建时会安装 FastAPI 与 Uvicorn，无需 npm 构建。`web_server.py` 内部启动单 worker Uvicorn；请勿自行增加 workers，目前待澄清上下文仍保存在进程内。程序读取 Render 的 `PORT`，自动接受 Render 分配的域名。不需要手动设置 `PORT` 或 `TRACEMATE_PUBLIC_HOST`。未挂载持久磁盘或数据库路径不在磁盘内时，Render 启动会主动报错，避免误把账号存到重部署即丢失的临时目录。

## 3. 填写环境变量

在 Render 的 Environment 页面填写，修改后重新部署。电脑上的系统环境变量及 `data/private/mail.json` 不会自动同步到云端。

| 变量 | 填写内容 |
| --- | --- |
| `DEEPSEEK_API_KEY` | 现有 DeepSeek API Key，自然语言规划需要 |
| `DEEPSEEK_MODEL` | 默认 `deepseek-flash`；使用你的账号已开通的有效模型名称 |
| `AMAP_WEB_SERVICE_KEY` | 高德 Web 服务 Key，供服务端步行规划等使用 |
| `AMAP_JS_API_KEY` | 高德 JavaScript API Key，供网页交互地图使用 |
| `AMAP_JS_SECURITY_CODE` | 上述 JS Key 对应的安全密钥；仅服务端使用 |
| `TRACEMATE_SMTP_HOST` | `smtp.qq.com` |
| `TRACEMATE_SMTP_PORT` | `465` |
| `TRACEMATE_SMTP_FROM` | 你的 QQ 发件邮箱地址 |
| `TRACEMATE_SMTP_USER` | 同一个 QQ 发件邮箱地址 |
| `TRACEMATE_SMTP_PASSWORD` | QQ SMTP 授权码，不是 QQ 密码 |

发件邮箱可以同时注册用户账号。不要把访客的邮箱写到 Render 配置里，访客在网页自行输入收件邮箱即可。未配置完整邮件服务时，游客模式仍可用，但不能完成邮箱登录。Starter 允许 SMTP 465 出站连接，实际 QQ 投递仍需上线后验证。

如果高德 Key 设置了域名或服务端 IP 白名单，请将最终网站域名、Render 服务页面提供的出站 IP 按对应 Key 类型加入已有白名单。不要混用 Web 服务 Key 与 JS Key。地图安全密钥通过原有 `/_AMapService/` 代理保存在服务端。

### 跟着攻略走（Make it mine）

- 在 Web Service 设置 `JUSTONEAPI_TOKEN` 以读取小红书笔记。不要把令牌放到前端或 Cron Job。
- 按上海时间自然日计算，全站 JustOneAPI 每天预留上限 5 元。按项目当前单价，每次付费短链转换、笔记详情请求各预留 0.15 元，包括失败请求和付费重试。预留金额用于控制请求量，实际账单以服务商为准。此上限不含模型与高德调用。
- 每个账号每天可用 3 篇不同攻略生成路线预览，链接、正文和截图共用次数。游客按浏览器的访客身份统计。当天重复导入相同内容不再占次数，导入报错会释放预留次数。进入路线预览即计次，包括部分站点暂时未连通的预览。打开已有行程、调整路线和重新核验不计次。
- 公开笔记按笔记 ID 复用解析结果，有效期为 7 个上海自然日。未见过的短链可能需要单独转换才能识别 ID。正文、自行上传的截图和混合输入仅按用户复用。每次创建独立路线并重新检查地图证据，沿用地图服务的缓存期限。
- 默认部署下，`/var/data/guide_budget.sqlite3` 保存 JustOneAPI 请求预留和响应缓存，`/var/data/make_it_mine.sqlite3` 保存个人次数、攻略解析缓存及任务。首次升级不会自动恢复旧容器临时目录中已丢失的计费记录。请保留持久盘和单 worker 配置。日期切换由应用处理，无需新增 Cron。

## 4. 上线后检查

1. 打开 Render 分配的 `https://你的服务.onrender.com/healthz`，应返回 `{"status":"ok"}`。健康检查不创建游客账号，也不调用收费外部 API。
2. 手机和 PC 打开主页，检查图片、中英文、两种规划模式、精选路线、地图和手动到达流程。
3. 生成路线并关闭页面，再用同一浏览器打开；确认路线和收藏可恢复。
4. 发送一次真实邮箱验证码、登录，在另一设备登录同一邮箱确认行程可见。
5. 在 Render 重新部署一次，确认账号、历史、收藏和当前路线保留。

HTTPS 是手机定位与朝向权限所需的环境；Safari 等浏览器仍可能要求用户允许权限。上线环境的 QQ、高德、DeepSeek 连通性须在以上验收中确认；本地部署测试不会代替这些真实调用。

## 5. 数据、备份与迁移

云端数据存于 `/var/data/tracemate.sqlite3`。本地 SQLite 不会自动上传，因此首次云部署默认是新数据库。若需要保留本机已有账号与行程，先通过备份脚本生成一致快照，再在正式开放注册前通过 Render SSH/SCP 迁移；迁移时停止写入，不能直接覆盖正在运行的数据库，也不能混用旧的 WAL/SHM 文件。不要通过 GitHub 迁移私人数据。

在 Render Shell 查看账号（同样可将 `users` 改为 `trips`、`favorites`）：

```sh
python scripts/view_account_data.py --db /var/data/tracemate.sqlite3 --table users
```

创建在线一致性备份，输出名每次换一个；脚本不会覆盖已有文件：

```sh
python scripts/backup_accounts.py --output /var/data/backups/accounts-20261105.sqlite3
```

通过 Render 的 SSH/SCP 功能下载该备份到电脑，再查看：

```powershell
python scripts/view_account_data.py --db "C:\备份目录\accounts-20261105.sqlite3" --table users
```

定期将备份下载到磁盘以外的位置。仅留在同一磁盘的备份不能防止误删服务/磁盘；也不要仅复制活跃 SQLite 主文件而遗漏 WAL。游客 Cookie 绑定浏览器和域名，从旧临时网址切换到 Render 后不会自动关联游客身份；已迁移的邮箱账号可重新登录找回。

当前为单实例 SQLite 部署，持久磁盘不能用于多实例共享；重新部署可能短暂停机。后续要水平扩容时再迁移至托管数据库，不能只增加实例数量。

## 6. 自定义域名与排错

- 使用自定义域名：先在 Render 添加并验证域名，再设置 `TRACEMATE_PUBLIC_HOST=walk.example.com`（只填域名，不带 `https://`、路径或结尾斜杠）。默认 `onrender.com` 域名仍会被接受；若绑定多个自定义域名，先选择一个作为主域名。
- `invalid_host`：检查自定义域名变量是否正确；不要设置旧的 `TRACEMATE_PUBLIC_HOST_FILE` 临时隧道配置。
- `persistent disk` 启动错误：确认磁盘确实挂载在 `/var/data`，且数据库变量为 `/var/data/tracemate.sqlite3`。
- 页面可打开但验证码不可用：检查云端的 5 项 SMTP 变量、授权码和 QQ 垃圾箱；不要在聊天或公开日志中粘贴授权码。
- 地图/自然语言不可用：检查对应 Key、配额、模型权限及白名单。核心页面仍可打开不能证明外部服务配置正确。

官方依据：[Web Service 与端口](https://render.com/docs/web-services)、[Blueprint 配置](https://render.com/docs/blueprint-spec)、[持久磁盘与文件传输](https://render.com/docs/disks)、[健康检查](https://render.com/docs/health-checks)、[Python 版本](https://render.com/docs/python-version)、[SMTP 出站限制](https://render.com/changelog/free-web-services-will-no-longer-allow-outbound-traffic-to-smtp-ports)。
