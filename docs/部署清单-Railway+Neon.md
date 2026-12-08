> **说明（2026-11 更新）**：前端 mock 模式已整体移除，现在只有一条链路——浏览器 → 真实后端 → 数据库。
> 下文提到的 `VITE_USE_MOCK` 开关已不存在，看到时忽略即可；`VITE_API_BASE` 仍然有效。

> **2026-11-29 实测补充（务必先读，能省三小时）**
>
> 本文原按 **Neon** 写，实际生产库是 **Railway 自带的 PostgreSQL（服务名 `what2eat-db`，挂着 volume）**。
> Neon 上那个 `what2eat` 项目建过但一直是 `Compute 0 CU-hrs / Storage 0 kB`，**从未被写入**，可以完全忽略。
> 第 3 节的 `DATABASE_URL` 请按「Railway Postgres」的填法操作。
>
> 下面两个坑这次都踩了，共同点是 **Railway 不报错、界面只显示 `Build failed`**，很难反查：
>
> **坑 1：内网变量叫 `DATABASE_PRIVATE_URL`，不叫 `DATABASE_URL`**
>
> Railway 新版 Postgres 模板的 Connect（Private Network）面板给的是
> `${{ what2eat-db.DATABASE_PRIVATE_URL }}`。若手填 `${{what2eat-db.DATABASE_URL}}`，
> 引用的是一个**不存在的变量名**，Railway 不报错、直接解析成**空字符串**：
> `settings.py` 取不到值 → 退回 `DB_HOST=127.0.0.1` → `settings_prod.py` 抛
> `ImproperlyConfigured: 生产环境的数据库地址是 127.0.0.1/localhost` → gunicorn 在 import 期就退出
> → 容器约 14 秒崩溃，健康检查连续 `service unavailable`，界面记成 `Build failed`（其实镜像构建是成功的）。
>
> **坑 2：连接串末尾的库名必须是 `/railway`**
>
> 同一个 Postgres 服务器上有多个 database：业务库叫 `railway`，另有一个空的维护库 `postgres`。
> 复制时末尾被截断、或写成 `/postgres` 时，**服务器连得上、`migrate` 也能跑**，但会从
> `auth.0001_initial` 开始一条条建表——看起来“部署成功”，实际连到了一个空库。
> 这种状态最难发现：站点能打开、接口返回 200，但注册账号、收藏、打卡记录全是空的。
>
> **判断是否连对库的硬指标只有一个**：migrate 打印 `No migrations to apply.`
> 看到 `Applying auth.0001_initial... OK` 就是连错库了，**此时不要让它上线**，
> 否则新容器会用空库顶掉生产库，历史数据（账号/收藏/打卡）全部“看不见”。
>
> **正确做法**：`what2eat-db` → Variables → 复制 `DATABASE_PRIVATE_URL` 的**字面值**
> （不要用 `${{ }}` 引用语法，它出错时静默变空串），粘到 `what2eat-api` 的 `DATABASE_URL`，
> 粘贴后核对三处：主机 `.railway.internal`、端口 `5432`、**末尾 `/railway`**。

# 部署清单：Railway（后端）+ PostgreSQL（原方案写的是 Neon）

> **平台选型结论（都实测过，不走代理）**
>
> | 平台 | 结果 |
> | --- | --- |
> | Render | ❌ `render.com` / `api.render.com` / `*.onrender.com` 直连超时，登录报 "We couldn't reach Render"，部署出来也没法访问 |
> | Koyeb | ❌ 2026-02 并入 Mistral AI 后**新注册用户不再有免费额度**（只有 Pro $29/月起），新账号进控制台只有一行公告，建不了服务 |
> | **Railway** | ✅ `railway.com`、`backboard.railway.app`、`*.up.railway.app` 全部直连可达；新用户 **30 天 $5 试用额度、不需要信用卡** |
> | Neon | ⚠️ 可达、也建过项目（`what2eat`，US East），但实测 `Compute 0 CU-hrs / Storage 0 kB`，**从未被写入**，本项目最终没用它（生产库是 Railway PostgreSQL） |
>
> 代码一行不用改：`Dockerfile` 已经在仓库根目录，Railway 会自动识别。

**总耗时约 15 分钟**：建服务 3 分钟 → 填变量 3 分钟 → 构建 5 分钟 → 验收 2 分钟。

---

## 0. 前置条件

| 需要 | 说明 |
| --- | --- |
| 代码已 push | 仓库根目录要有 `Dockerfile`，`backend/core/management/commands/bootstrap.py` 也要在 |
| 数据库连接串 | **Railway Postgres**：`what2eat-db` → Variables → 复制 `DATABASE_PRIVATE_URL` 的**字面值**（形如 `postgresql://postgres:xxx@what2eat-db.railway.internal:5432/railway`）。若坚持用 Neon，则 `console.neon.tech` → Connect → 勾 Pooled → 复制 `postgresql://...?sslmode=require`（本项目实测未使用 Neon） |
| GitHub 账号 | 团队上游是 `Ares5807/what2eat`；**部署实际用的是 fork `TemperanceLiu7/what2eat`**（见第 2 节说明，Railway 的 Source Repo 一旦指错，push 再多也不会生效） |

---

## 1. Railway 注册（2 分钟）

1. 打开 <https://railway.com> → 右上 **Login** → **Login with GitHub**
2. 第一次会让你授权 Railway 的 GitHub App：选 **Only select repositories** → 勾 `what2eat`
3. 登录后是空的 Dashboard，正常。**不需要填信用卡**，注册即送 30 天 $5 额度

> 免费额度能撑多久：小服务（0.5 GB 内存、0.1 vCPU）24 小时不睡约 $7/月，$5 大概 3 周。
> 第 5 步开启「App Sleeping」后，没流量时不计费，同一份额度能撑几个月，够答辩用。

---

## 2. 建服务（3 分钟）

1. 点 **New Project** → **Deploy from GitHub repo** → 选仓库。**选你实际会 push 的那个**：本项目的 Railway 连的是 fork `TemperanceLiu7/what2eat`，因为 `origin` 双推里它是每次都同步的那个（上游 `Ares5807/what2eat` 队友也在推，指向它反而会落后）
2. Railway 会自动扫描仓库：根目录有 `Dockerfile` 时，Builder 会显示 **Dockerfile**，不用改
3. 服务创建后立刻开始构建，先别管它，去做第 3 步

> 如果它误判成 Nixpacks：进服务 → **Settings** → **Build** → Builder 改成 **Dockerfile**，Path 留 `Dockerfile`。
>
> 连错的典型现象：改完代码 Redeploy，部署记录却一直停在**某条旧提交**上，Build 只花几秒。
> 去 **Settings → Source** 核对仓库名与实际推送地址是否一致。

---

## 3. 填环境变量（3 分钟）

服务页 → **Variables** → 右上 **RAW Editor**，把下面整段粘进去，再把三个 `<...>` 替换掉：

> ⚠️ RAW Editor 打开的是**全部变量的文本视图**，粘贴会覆盖原有内容。**只在首次建服务时用**；
> 服务已经在跑、只想补一个变量时，用 `+ New Variable` 单条加，别碰 RAW Editor（容易把
> `DATABASE_URL`、`SECRET_KEY` 一起冲掉，表现为“改了一个无关变量，服务反而起不来”）。

```
DJANGO_ENV=prod
SECRET_KEY=<粘贴 50 位随机串>
DB_ENGINE=postgres
DATABASE_URL=<粘贴 what2eat-db 的 DATABASE_PRIVATE_URL 字面值，末尾必须是 /railway>
ALLOWED_HOSTS=.up.railway.app,localhost
CORS_ALLOWED_ORIGINS=https://what2eat-campus.netlify.app
CSRF_TRUSTED_ORIGINS=https://what2eat-campus.netlify.app
ADMIN_USERNAME=admin
ADMIN_PASSWORD=<你自己定的后台密码>
LLM_API_KEY=<你的模型 Key，可不填>
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
PYTHONUNBUFFERED=1
```

生成 `SECRET_KEY`（PowerShell）：

```powershell
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

- `LLM_API_KEY` 不填也能跑：`/api/recognize/` 会降级成手动填菜名（返回 `ready:false` +「未配置视觉模型」，**不报错**，很容易被当成“识别功能坏了”）。注意 `LLM_BASE_URL` / `LLM_MODEL` 是模板自带的，按字母序 `LLM_API_KEY` 应排在两者**上方**——看到那两个在、就以为配好了，是这次卡住的直接原因
- `DATABASE_URL` **不要用 `${{ }}` 引用语法**（尤其别手打），写错变量名时平台静默返回空串；直接粘 `DATABASE_PRIVATE_URL` 的字面值最稳
- 粘贴后核对连接串三处：主机 `...railway.internal`、端口 `5432`、**末尾 `/railway`**（末尾错库名 = 连到空库）
- 两个 `ORIGINS` 必须写完整 `https://域名`，**不能带结尾斜杠**
- 粘完点 **Save**，Railway 会自动重新部署一次

---

## 4. 开域名 + 对端口（2 分钟）

1. 服务页 → **Settings** → **Networking** → **Public Networking** → **Generate Domain**
2. 端口填 **8000**（我们的 `gunicorn` 绑 `$PORT`，缺省 8000；若 Railway 在 Variables 里已自动注入 `PORT`，就填它的值，两个保持一致即可）
3. 生成后拿到 `https://what2eat-api-production-xxxx.up.railway.app` 这样的域名
4. **Settings** → **Region** 选 **US East (Virginia)** —— 和 Neon 的 `us-east-1` 同区，数据库往返延迟最低

> 健康检查不用填，Railway 以「端口能连上」为准。若想填 Path，用 `/api/health/`。

---

## 5. 省钱开关（30 秒，强烈建议）

**Settings** → **Serverless**（或 Deploy 里的 App Sleeping）→ 打开。
没流量 5 分钟后自动休眠，请求来了再唤醒（冷启动 5~10 秒，答辩演示前先打开一次预热）。

---

## 6. 看构建日志

**Deployments** → 最新一条 → **View Logs**，应依次出现：

```
Successfully installed Django-5.2.x psycopg-3.x gunicorn-x whitenoise-x
154 static files copied ... 444 post-processed
[boot] pwd=/app
[boot] PORT='8080' 监听参数: --bind 0.0.0.0:8080
[boot] 代码标记: hosts-merge-v2
[boot] 生效 ALLOWED_HOSTS: [...]
[boot] 1/3 gunicorn 已启动 pid=1        ← 端口先开，不依赖迁移结果
Listening at: http://0.0.0.0:8080
[boot] 2/3 migrate OK
Running migrations: No migrations to apply.   ← 关键：连对了库
[boot] 3/3 bootstrap OK                 ← 17 档口 / 18 菜 / 36 学籍
[boot] 启动链结束，转为等待 gunicorn（此后的日志都是请求日志）
```

> 看日志的两个要点：
> - **必须看 Deploy Logs，不是 Build Logs**。Build Logs 到 `railway.push.duration` 就结束了，
>   容器起不来的真实原因（`ImproperlyConfigured`、gunicorn Traceback）只出现在 Deploy Logs。
> - 界面上的 `Build failed` **把健康检查失败也算进去**，不等于镜像没构建成功。先看
>   `railway.push.duration` 有没有出现——出现了就说明镜像 OK，问题在运行期。

---

## 7. 验收后端（2 分钟）

| 打开 | 期望 |
| --- | --- |
| `https://<你的域名>/api/health/` | `{"ok":true,"data":{"database":"up","dishes":21,"shops":8,"students":36}}` |
| `https://<你的域名>/api/dishes/` | 18 道菜 |
| `https://<你的域名>/api/docs/` | Swagger 能打开 |
| `https://<你的域名>/admin/` | `admin` + 你设的密码能登录 |

返回 503 说明库没通：看日志里 `migrate` 那一段。`dishes:16` 说明 `bootstrap` 已经把数据灌进库了。
`students` 会从 36 往下走（每有一个账号成功绑定学号，对应占位记录就被消耗），这个数字变化本身就是学籍链路可用的证据。

---

## 8. 前端接真接口

**当前实际采用：Netlify 连 GitHub 仓库自动构建**（2026-11-29 起）。`Project configuration → Developer settings →
Continuous deployment → Repository → Link repository`，绑定 fork `TemperanceLiu7/what2eat`、分支 `main`，构建参数：

| 字段 | 值 |
| --- | --- |
| Base directory | 留空 |
| Build command | `pnpm run build` |
| Publish directory | `dist` |

**必须先加三个环境变量再点 Link**——点 Link 的瞬间它会立即构建一次，变量没生效就会直接上线一个连错后端的版本：

```
VITE_API_BASE = https://what2eat-api-production.up.railway.app/api   # 结尾不要斜杠
NODE_VERSION  = 22
```

连上后每次 `push` 自动构建（约 2 分钟），不用再打 zip。想手动应急再用下面的路线 A。

### 路线 A：Netlify 直传（应急，最快）

1. 本地构建，接口地址在**构建时**固化进产物：

   ```bash
   cd what2eat
   VITE_API_BASE="https://<你的后端域名>/api" npx vite build
   ```

2. 把 `dist/` 打成 zip（**压缩包根目录必须直接是 `index.html`**，不能多套一层 `dist/`）
3. 打开 <https://app.netlify.com/drop>，拖进去；未登录可先用邮箱注册，不必用 GitHub 登录
4. 进入站点 → **总览页顶部青色的 `Make public` 按钮** → 确认

> **必踩的坑**：Netlify 2026 新建站点默认 **Visitor access = Private**，只有登录该团队的人能看，
> 匿名访问 `/`、`/index.html`、`/assets/` 全部 401，响应头指向 `app.netlify.com/edge-access`。
> 开关**不在**团队 Settings，也**不在** Project configuration 里，就是总览页那个 `Make public` 按钮。
> 下面那张「Protect and secure access / Upgrade to protect」是 Pro 套餐的密码保护推销卡，不要点。
>
> **验收必须用匿名 curl**，你浏览器里能打开不算数——你的会话带着团队登录态，天然能过这道门：
>
> ```bash
> curl -s -o /dev/null -w "%{http_code}\n" https://<站点>.netlify.app/
> # 要 200；再测一个深链接，验证 SPA 回退：/eat 也要 200
> ```

### 路线 B：Cloudflare Pages（push 自动构建）

1. Cloudflare → **Workers & Pages** → 你的项目 → **Settings** → **Environment variables** → **Production**
2. 两条：

   | 变量 | 值 |
   | --- | --- |
   | `VITE_API_BASE` | `https://<你的域名>/api`（**结尾不要斜杠**） |
   | `VITE_USE_MOCK` | `false`（必须正好是 `false`） |

3. **Deployments** → 最新一条右侧 `...` → **Retry deployment**（Vite 变量构建时注入，不重建不生效）

### 跨域（两条路线都要做一次）

后端必须放行前端域名，否则浏览器收到 204 预检但**一个 `access-control-*` 头都没有**，请求直接被拦。
后端已内置正则，`.netlify.app` / `.pages.dev` / `.vercel.app` 三类平台域名自动放行，换站点不用改代码；
自定义域名仍需把 `CORS_ALLOWED_ORIGINS` 设成 `https://<域名>`（精确匹配、不带尾斜杠）。

**验收**：F12 → Network 能看到 `/api/health/`、`/api/dishes/random/` 的 200；抽到的菜与 `/admin/core/dish/` 一致；
**换手机/换浏览器再抽，收藏和打卡还在** ← 这条才证明真进库了。

---

## 9. 常见坑

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 构建失败 `No module named 'psycopg'` | Builder 用了 Nixpacks + `requirements.txt` | Builder 改成 **Dockerfile** |
| 启动即退出，`生产环境必须设置环境变量 SECRET_KEY` | 漏了 `SECRET_KEY` | 补 50 位随机串 |
| 部署卡住：镜像构建成功（有 `railway.push.duration`），容器起 10 余秒就崩，健康检查连续 `service unavailable`；Deploy Logs 报 `settings_prod.py:46 ImproperlyConfigured: 生产环境的数据库地址是 127.0.0.1/localhost` | **`DATABASE_URL` 在容器里是空值**。最常见是引用了不存在的变量名——Railway 新版 Postgres 模板内网地址叫 **`DATABASE_PRIVATE_URL`**，写成 `${{what2eat-db.DATABASE_URL}}` 时会静默解析成空串，`settings.py` 于是退回 `DB_HOST=127.0.0.1` | 别用 `${{ }}`，直接粘 `DATABASE_PRIVATE_URL` 的**字面值**到 `DATABASE_URL`；核对主机 `...railway.internal`、端口 `5432`、末尾 `/railway` |
| 部署“成功”了，但站点打开数据全空、注册/收藏都没了；Deploy Logs 里 migrate 从 `Applying auth.0001_initial... OK` 开始一条条建表 | **连到了空库**：连接串末尾库名不是 `/railway`（被截断或写成了 `postgres` 维护库）。服务器连得上、migrate 能跑，所以不报错 | 立刻把 `DATABASE_URL` 改回末尾 `/railway` 的那串再部署。**看到 `Applying auth.0001_initial` 就不要让它上线**，否则空库会顶掉生产库 |
| 换回正确连接串后，Deploy Logs 出现 `No migrations to apply.` | ✅ 不是故障，这是**连对库的硬指标**：原库早已迁移完成 | 无需处理 |
| `/api/recognize/` 返回 `{"dishes":[],"note":"未配置视觉模型，请手动选择菜品","ready":false}`，前端不报错、静默降级成手动选菜 | `LLM_API_KEY` 没进容器。注意模板里 `LLM_BASE_URL`/`LLM_MODEL` 本来就有，按字母序 key 应排在它们**上方**，缺了也不显眼 | Variables 里补 `LLM_API_KEY=sk-...`（值不加引号），保存后必须重新部署——该变量在启动时读一次，不重启等于没改 |
| 域名打开 404 / 502 | 域名指向的端口和应用监听的端口不一致 | Networking 里的端口与 `PORT` 变量对齐，缺省都用 8000 |
| 400 `DisallowedHost: Invalid HTTP_HOST header: 'healthcheck.railway.app'` | Railway 存活探针固定用这个 Host 打容器，和业务域名无关；白名单只写业务域名就把它挡在外面，平台一直判定实例不健康 | 已由 `backend/config/settings.py` 自动并入 `healthcheck.railway.app`、`RAILWAY_PUBLIC_DOMAIN` 与 `.up.railway.app` 后缀，**无需再配变量**；旧版代码需在 `ALLOWED_HOSTS` 里补 `.up.railway.app,healthcheck.railway.app` |
| 改完代码重新部署，但部署记录一直停在某条**旧提交**上，Build 只花几秒 | Railway 的 **Source Repo** 指向的是 fork（如 `TemperanceLiu7/what2eat`），而 `git push` 推的是上游团队仓库（`Ares5807/what2eat`），两边不是同一个仓库 | Settings → Source 里那个仓库必须和实际推送的地址一致。本仓库已把 `origin` 配成一次推两个仓库：`git remote set-url --add --push origin <仓库A>` + `git remote set-url --add --push origin <仓库B>` |
| migrate 打印了 `No migrations to apply.`，但之后**进程直接退出**（没有 `[boot] 1/3 gunicorn 已启动` / 没有 `Listening at:`），健康检查一直失败 | Settings → Deploy 里的 **Custom Start Command** 非空，覆盖了镜像的 `ENTRYPOINT`，迁移跑完就退出（与上一条“连对库”的区别：上一条后面还有 `[boot] 1/3 gunicorn 已启动`） | 清空 Custom Start Command → Redeploy。启动链写在 `docker-entrypoint.sh`，命令行里不该再填任何东西 |
| 接口 500 `relation "core_dish" does not exist` | 没建表 | 启动命令里必须 `migrate --no-input` |
| `/admin/` 样式全丢 | collectstatic 没跑 | Dockerfile 里那一步不能删 |
| 前端报 CORS，预检 204 但没有任何 `access-control-*` 头 | `CorsMiddleware` 只做精确匹配，前端换域名后 Origin 不在白名单 | 已内置正则，`.netlify.app` / `.pages.dev` / `.vercel.app` 自动放行；自定义域名把 `CORS_ALLOWED_ORIGINS` 设成 `https://<域名>`（无尾斜杠） |
| 站点能自己打开，别人打开是 Netlify 登录页 / 401 | 新建站点默认 **Visitor access = Private** | 项目总览页顶部点青色 `Make public`，立即生效，不用重新部署；验收必须用匿名 curl |
| 接口很慢（>1s） | 应用与数据库跨区；**也可能只是 Railway 边缘代理开销**（实测 404 不查库的路径同样 1–3s，所以别用响应时间判断数据库位置） | Region 选 **US East (Virginia)** 与库同区；真要确认库在哪，看 `DATABASE_URL` 的主机名 |
| 服务器上明明有数据，`db_table` 也对，但接口就是空 | 连到了同一 Postgres 实例里的另一个 database | 看连接串末尾库名，业务库是 `/railway` |
| 试用额度用光 | 服务常驻不休眠 | 开 App Sleeping；或升级 Hobby $5/月 |

---

## 10. 一句话总结

> 换平台只是换了「跑在哪台机器上」：`DATABASE_URL` 指到数据库，容器里 `migrate + bootstrap + gunicorn`，
> `/api/health/` 一返回 `database: up` 就算通，前端把 `VITE_API_BASE` 指过去即可。

本次实际落地（2026-11-17，2026-11-29 复核）：

- 前端 <https://what2eat-campus.netlify.app>（Netlify 从 fork `TemperanceLiu7/what2eat` 自动构建，`pnpm run build` → `dist`）
- 后端 <https://what2eat-api-production.up.railway.app>（Railway Docker + gunicorn，`[boot] PORT='8080'`）
- 数据库 **Railway PostgreSQL `what2eat-db`**（内网 `what2eat-db.railway.internal:5432`，库名 `railway`），
  容器启动自动迁移 + 种子（17 档口 / 18 菜 / 36 学籍来自 `backend/data/students.csv`）
- 图片识别 `/api/recognize/`：`LLM_API_KEY` + `deepseek-chat`，实测三张真实菜品照 `ready:true` 并返回合理菜名
- 学籍核验 `/api/auth/bind-student/`：真实学号 + 姓名 + 学院三项全对才通过；`/api/health/` 的 `students` 计数会随绑定递减
