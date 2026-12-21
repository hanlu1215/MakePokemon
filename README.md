# Pokémon TCG Print Studio

一个在 Windows 本地运行的宝可梦 TCG 卡牌打印工作站：**逐张搜索卡牌 → 加入打印清单 → 调整份数 / 手动上传高清图 → 按真实毫米尺寸排版 → 导出可直接打印（含双面与校准页）的 PDF**。

- 不需要整理整套卡组列表：想打哪张，就搜哪张、加哪张
- 搜索不到高清资源（或在线完全没有图片）的卡牌，可以在搜索结果、打印清单或打印清单确认页直接上传自己的 JPG / PNG / WEBP 图片替换
- 运行方式：本地 Web 应用，浏览器访问 `http://127.0.0.1:8000`（仅监听回环地址，不对外网开放）
- 既可在 Windows 本机直接运行，也可用 Docker 部署到 NAS 供局域网共享（见第 3 节）；无需云服务器或账号系统
- 没有网络时，仍可使用已缓存的卡牌和图片完成搜索、添加与打印
- 界面、错误提示、文档均为中文；**在线搜索优先使用简体中文卡库**（CardCorpus 简中目录，无需 API Key），中文卡名（如“友好宝芬”“多龙巴鲁托ex”）与英文卡名（如 Buddy-Buddy Poffin）都能搜到简中版本，并自动匹配高清简中卡图；未收录时才回退到 Scrydex / PokemonTCG API，并按内置参考译名换算英文名再搜（例如“友友宝芬”→“Buddy-Buddy Poffin”）

---

## 1. 功能一览

| 模块 | 说明 |
| --- | --- |
| 单卡搜索 | 按**卡牌名称**模糊搜索，或填写**系列代码 + 卡牌编号**精确定位，也可三者同时填写；**优先检索 CardCorpus 简体中文卡库**：简中卡名（如“友好宝芬”“多龙巴鲁托ex”）、英文卡名（如 Buddy-Buddy Poffin）和官方中文系列代码（如 CSV7C）都能搜到简中版本；简中卡库没有结果时回退到 Scrydex / PokemonTCG API，并按参考译名表把中文名换算为英文名再查并标注；默认在线优先，离线自动回退本地缓存；可点“重新在线搜索”强制刷新 |
| 搜索结果 | 每个结果展示卡图、名称、系列、编号、语言、来源与按 63 × 88 mm 估算的有效 DPI；简中结果优先自动匹配高清简中卡图（733×1024、866×1206、1124×1550 等），源站只有小图时才回退到 CardCorpus 图片并如实提示低清；有多个版本 / 语言时全部列出，由你挑选，不会自动替你决定 |
| 手动高清上传 | ① 搜索结果的在线图片缺失或低于约 294 DPI（300 DPI 允许 2% 容差）时，会显示黄色提示和“上传高清图片替换”按钮；② 任何搜索结果都可以点“手动上传图片”；③ 打印清单里的低清 / 缺图条目有“低清 / 缺图”标记和上传按钮；④ 打印清单确认页的“上传高清图”按钮。已在清单里的卡牌上传 = **只替换卡图、不改变份数**；不在清单里的卡牌上传 = 用你的图片添加并计入指定数量 |
| 自定义卡牌 | 数据库完全搜不到的卡牌，可在“手动添加自定义卡牌”中选择图片：**卡牌名称默认自动填入图片文件名（去掉扩展名），并可随时修改**；系列代码、编号可选，数量可设，加入清单 |
| 打印清单 | 右侧清单实时显示项数 / 总张数 / 已选打印张数；支持 +/- 调整份数、移除条目（**点垃圾桶直接删除，不弹确认**）、直接搜索继续添加；同一张卡重复加入会自动合并数量 |
| 清单确认 | 调整“数量”与“打印份数”（把打印份数设为 0 可暂不打印）；“全部打印 / 全部不选”一键切换；顶部 **清空清单** 按钮可一键清空全部条目（会弹出确认，缓存的图片不会删除）；更换图片、重新搜索、移除；只打印其中几张时会自动拼成一页 |
| 打印预览 | A4 / A5 / Letter、自定义卡牌尺寸、手动列数 + 自动行数、横纵间距、最小边距、裁切线、卡牌边框；实时预览正面 / 背面，位置与 PDF 使用同一套毫米坐标 |
| PDF 引擎 | ReportLab 毫米单位排版；标准卡牌严格 63 × 88 mm；图片保持原始比例不拉伸；在线图片低于 300 DPI 且未替换为手动高清图时，导出前必须明确确认；自动分页；0.25pt 裁切线不覆盖卡面 |
| 双面打印 | 上传统一卡背；长边翻转 / 短边翻转；正反面页面对应（含最后一页不满的情况）；水平 / 垂直偏移校准；可分别导出完整 / 仅正面 / 仅背面 PDF |
| 校准测试页 | 4 页 PDF（正面 / 长边背面 / 正面 / 短边背面），带中心十字线与卡位标签，先测翻转方向再调偏移 |
| 本地持久化 | SQLite 保存卡牌库、打印清单项目、设置与 PDF 输出记录；`data/decks/deck_*.json` 项目快照；删除项目不会删除公共卡牌图片缓存 |
| 安全 | API Key 仅后端读取；上传限制类型/大小/解码像素并重新编码为 JPEG；Host 校验；路径白名单；不执行任何用户上传的脚本 |

> 旧版的“粘贴整套卡组文本并自动匹配”入口已从前端流程中移除。`DeckParser` 与 `/api/decks/parse`、`/api/decks` 等接口及示例文本作为兼容能力保留在项目中（见第 6 节），不影响新的单卡搜索流程。

---

## 2. 快速开始（Windows 10 / 11）

### 2.1 环境要求

- Windows 10 / 11
- Python **3.12 或更高版本**（安装时勾选 *Add python.exe to PATH*）
- 现代浏览器（Edge / Chrome / Firefox）

### 2.2 一键启动

1. 双击项目根目录的 **`start.bat`**。
2. 首次运行会自动：检查 Python → 创建 `.venv` 虚拟环境 → 安装 `requirements.txt` → 初始化 SQLite → 启动 FastAPI → 自动打开默认浏览器。
3. 浏览器访问 `http://127.0.0.1:8000`，按顶部四个步骤操作。
4. 停止服务：在运行窗口按 `Ctrl+C`，或双击 **`stop.bat`**。

> `start.bat` 会显示每一步日志；出错时会停下并给出明确原因（未安装 Python、依赖安装失败、数据库无法初始化、端口被占用等）。

可选参数：`start.bat --no-browser`（不自动打开浏览器）、`start.bat --port 8010`。

### 2.3 配置数据源（简中卡库开箱即用）

**简体中文搜索与卡图不需要任何 API Key**：默认启用 CardCorpus 简中卡库（名称/系列/编号/卡图，数据 CC BY 4.0）并自动匹配 PokeInvest 的公开高清简中卡图镜像。首次搜索会下载约 5 MB 的简中卡牌目录到 `data/cache/cardcorpus/`，之后本地缓存 7 天，重启无需重新下载。

如需英文/日文等补充数据源或自定义配置，可复制 `.env.example` 为 `.env`：

```dotenv
# 可选：关闭/开启简中卡库（默认 true）与高清卡图镜像匹配（默认 true）
CARDCORPUS_ENABLED=true
CARDCORPUS_HD_IMAGES=true

# 可选：Scrydex（简中卡库未收录的卡牌才会回退到这里）
SCRYDEX_API_KEY=your_api_key
SCRYDEX_TEAM_ID=your_team_id
# 可选：语言范围，例如 en / ja；留空表示使用未限定语言的接口（保留 API 返回的全部语言）
SCRYDEX_LANGUAGE=
```

- **没有配置 Scrydex 也能运行**：优先简中卡库 CardCorpus，其次 PokemonTCG API（兼容数据源，已进入弃用阶段）和本地缓存；也可以直接手动上传卡图完成打印。
- 修改 `.env` 后重启服务生效。
- `.env` 已被 `.gitignore` 忽略，**不要把真实 Key 写入前端文件或提交到仓库**。浏览器端只能拿到“是否已配置”的布尔状态。

### 2.4 手动启动 / 开发

```bat
.venv\Scripts\python.exe -m app.init_db
.venv\Scripts\python.exe -m app.launch
:: 或
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

运行测试：

```bat
.venv\Scripts\python.exe -m pytest
```

---

## 3. Docker / NAS 局域网部署

应用已经打包为多架构镜像并托管在 GitHub Container Registry（GHCR）：

```text
ghcr.io/hanlu1215/makepokemon:latest      # linux/amd64 + linux/arm64
```

三种部署方式任选其一：

| 方式 | 适合场景 | 入口命令 |
| --- | --- | --- |
| **A. 直接 `docker pull`**（最快，不用 clone、不用构建） | 只想在 NAS 上跑起来 | `docker pull ghcr.io/hanlu1215/makepokemon:latest`，或把 `docker-compose.nas.yml` 放到 NAS 目录后 `docker compose -f docker-compose.nas.yml up -d` |
| **B. `git clone` + 拉取镜像** | 想保留源码、compose 与 `.env` 便于更新 | `git clone https://github.com/hanlu1215/MakePokemon.git` → `docker compose pull && docker compose up -d` |
| **C. 源码本地构建** | 改了代码 / 无法访问 GHCR / fork | `docker compose -f docker-compose.build.yml up -d --build` |

镜像由 GitHub Actions 自动构建并推送（见 3.3）。首次发布后，如果 `docker pull` 提示 `denied` / `unauthorized`，请把 GHCR 包设为公开（见 3.3 末尾）。

### 3.1 方式 A：直接 `docker pull` 部署（推荐）

NAS 上只需要 Docker（不需要克隆仓库、不需要在 NAS 上安装 Python 或编译）：

```bash
docker pull ghcr.io/hanlu1215/makepokemon:latest

mkdir -p /volume1/docker/pokeprint/data /volume1/docker/pokeprint/output

docker run -d --name pokeprint-studio --restart unless-stopped \
  -p 8000:8000 \
  -v /volume1/docker/pokeprint/data:/app/data \
  -v /volume1/docker/pokeprint/output:/app/output \
  -e PUID=1026 -e PGID=100 -e TZ=Asia/Shanghai \
  -e POKEPRINT_ALLOWED_HOSTS='*' \
  -e SCRYDEX_API_KEY=your_key -e SCRYDEX_TEAM_ID=your_team \
  ghcr.io/hanlu1215/makepokemon:latest
```

把 `/volume1/docker/pokeprint` 换成 NAS 上的实际路径，`PUID` / `PGID` 换成拥有该目录的 NAS 用户（SSH `id` 查看）；不填 Scrydex Key 也能启动。然后浏览器打开 `http://<NAS-IP>:8000`。

如果更喜欢用 Compose，又不想克隆整个仓库：只需把仓库里的 `docker-compose.yml` 和（可选）`.env.example` 两个文件放到 NAS 的同一目录（重命名 `.env.example` 为 `.env` 并修改），然后：

```bash
docker compose pull
docker compose up -d
```

`docker-compose.yml` 直接引用 `ghcr.io/hanlu1215/makepokemon:latest`（可用 `.env` 的 `POKEPRINT_IMAGE` 覆盖），`docker compose up -d` 在本地没有镜像时也会自动拉取。

**更精简的 NAS 版：`docker-compose.nas.yml`**（与上面的 `docker run` 命令一一对应，不依赖 `.env`）：

```bash
# 把 docker-compose.nas.yml 放到 NAS 的任意目录（例如 /volume1/docker/pokeprint/）
docker compose -f docker-compose.nas.yml pull
docker compose -f docker-compose.nas.yml up -d
```

- 文件映射固定为相对路径：`./data:/app/data`、`./output:/app/output`。Docker Compose 按 **compose 文件所在目录** 解析相对路径（不是执行命令时的当前目录），所以数据和 PDF 一定保存在脚本旁边；移动/备份整个文件夹即可。
- 端口 `8000:8000`、`TZ=Asia/Shanghai`、`POKEPRINT_ALLOWED_HOSTS=*` 直接写在文件里；`PUID` / `PGID` 默认被注释掉——省略时容器以默认的 `1000:1000` 运行并把 `./data`、`./output` 归属为 `1000:1000`。只有 NAS 共享文件夹带 ACL 限制或想让文件归属你的 NAS 用户时，才取消注释并填成 `id` 查到的 UID/GID（如群晖 `1026:100`、Unraid `99:100`）。需要 Scrydex 时在 `environment` 里填写 `SCRYDEX_API_KEY` / `SCRYDEX_TEAM_ID`。
- 如果该目录里只有这一个 compose 文件，可以把它改名为 `docker-compose.yml`，之后直接 `docker compose pull && docker compose up -d`。

### 3.2 方式 B：`git clone` 部署

仓库已包含全部 Docker 文件（`Dockerfile`、`docker-compose.yml`、`docker-compose.build.yml`、`docker/entrypoint.sh`、`.env.example`、`.github/workflows/docker-publish.yml`），直接克隆即可：

```bash
cd /volume1/docker
git clone https://github.com/hanlu1215/MakePokemon.git pokeprint
cd pokeprint

# 可选：配置 Scrydex Key、端口、PUID/PGID、时区
cp .env.example .env
nano .env

# 拉取 GHCR 上已构建好的多架构镜像并启动（不会在 NAS 上编译）
docker compose pull
docker compose up -d
```

- 默认使用 GHCR 预构建镜像，**无需在 NAS 上 `--build`**；首次启动后 `docker compose ps` 应显示 `healthy`。
- 想从源码本地构建（改代码、fork、或无法访问 GHCR 时）：`docker compose -f docker-compose.build.yml up -d --build`（两个 compose 文件容器名相同，二选一即可）。
- 更新到最新版本：

  ```bash
  cd /volume1/docker/pokeprint
  git pull --ff-only
  docker compose pull
  docker compose up -d
  ```

  数据保存在未纳入 git 的 `./data` 与 `./output`（已在 `.gitignore` 中），`git pull` 不会覆盖你的数据库、卡牌缓存、手动上传图片、设置与导出的 PDF。
- 国内网络访问 GitHub / GHCR 较慢时，可先在本机 `git clone` 后推送镜像到自己的私有仓库/阿里云镜像加速，或改用方式 C 并配置 Docker 镜像加速器。
- 私有 fork：把 `docker-compose.yml` 的 `image`（或 `.env` 的 `POKEPRINT_IMAGE`）改成你自己的 GHCR 镜像地址，并改 `.github/workflows/docker-publish.yml` 的 `images:`（当前为 `ghcr.io/${{ github.repository_owner }}/makepokemon`，会自动跟随 fork 的 owner）。

### 3.3 GitHub Actions 自动构建与发布（GHCR）

工作流文件：[.github/workflows/docker-publish.yml](.github/workflows/docker-publish.yml)

- 触发条件：推送到 `main` 分支、推送 `v*` 标签（如 `v1.0.0`）、或在 GitHub Actions 页面手动 `Run workflow`。
- 构建内容：`linux/amd64` 与 `linux/arm64`（QEMU + Buildx），使用 GitHub Actions 缓存；推送到 `ghcr.io/<repo-owner>/makepokemon`。
- 标签规则：
  - 推送到 `main` → `latest`、`main`、`sha-<短哈希>`；
  - 推送标签 `v1.2.3` → `1.2.3`、`1.2`、`v1.2.3`、`sha-<短哈希>`；
  - 任意推送均带 `sha-<短哈希>`，方便回滚到具体提交。
- 权限：使用自动提供的 `GITHUB_TOKEN`（`permissions: packages: write`），**不需要在仓库里配置任何 Secret**；`SCRYDEX_API_KEY` 等运行期环境变量由 NAS 上的 `.env` / `docker run -e` 提供，不会打进镜像。
- 查看构建结果：GitHub 仓库页面 → **Actions** → “Build and publish Docker image (GHCR)”。构建成功后可在仓库页面右侧 **Packages** 或个人主页 → Packages 看到 `makepokemon`。
- **让 NAS 免登录 `docker pull`**：新创建的 GHCR 包默认为私有。首次构建成功后，打开 `https://github.com/users/hanlu1215/packages/container/makepokemon/settings`（或 GitHub → 个人头像 → Packages → makepokemon → Package settings）→ Danger Zone → **Change visibility → Public**。如果不想设为公开，也可以在 NAS 上先 `docker login ghcr.io`（用户名 GitHub 用户名，密码使用带 `read:packages` 权限的 Personal Access Token）。
- 本地验证镜像架构与标签：

  ```bash
  docker buildx imagetools inspect ghcr.io/hanlu1215/makepokemon:latest
  docker pull --platform linux/arm64 ghcr.io/hanlu1215/makepokemon:latest   # ARM NAS 可指定平台
  ```

- 发布正式版本：给提交打 tag 并推送即可，例如 `git tag v1.0.0 && git push origin v1.0.0`。

### 3.4 容器里发生了什么

- 镜像基于 `python:3.12-slim-bookworm`，依赖只来自 `requirements.txt`；不包含 `.env`、本地 `data/`、`output/`、`.venv`、测试与临时文件（见 `.dockerignore`）。
- 启动命令：`python -m app.init_db` 初始化 SQLite → 单进程 `uvicorn app.main:app --host 0.0.0.0 --port 8000`（单 worker 是有意设计：SQLite + 进程内数据源熔断缓存；家庭/小团队并发足够，已开启 SQLite WAL 与 5 秒 busy_timeout）。
- `docker/entrypoint.sh` 以 root 启动，把 `/app/data`、`/app/output` 属主调整为 `PUID:PGID`（默认 `1000:1000`），再用 `gosu` 以该用户身份运行应用（非 root 运行服务）。支持群晖等 NAS 的任意 UID/GID。
- 内置 `HEALTHCHECK`：每 30 秒请求一次 `http://127.0.0.1:8000/api/health`。
- 端口：容器内固定 `8000`；宿主机端口由 `APP_PORT`（默认 8000）决定，例如 `APP_PORT=8010` 后访问 `http://<NAS-IP>:8010`。
- 时区：Compose 默认 `TZ=Asia/Shanghai`，影响项目默认名称与导出文件名里的时间。
- 持久化：`./data → /app/data`（`pokeprint.db`、`cards/` 缓存、`uploads/` 手动上传图片、`back/` 卡背、`decks/` 快照），`./output → /app/output`（`pdf/` 导出文件）。删除/重建/升级容器不会丢数据。

常用维护命令（Compose 两种文件通用，构建文件加 `-f docker-compose.build.yml`）：

```bash
docker compose ps                 # 查看状态（含 healthy）
docker compose logs -f            # 查看运行日志
docker compose pull && docker compose up -d   # 更新到最新 GHCR 镜像
docker compose restart            # 重启
docker compose down               # 停止并删除容器（不会删除 ./data 与 ./output）
docker inspect --format '{{.State.Health.Status}}' pokeprint-studio   # 健康检查
```

### 3.5 环境变量（`docker-compose.yml` 从同目录 `.env` 读取）

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `APP_PORT` | `8000` | NAS 宿主机对外发布的端口 → 容器 8000 |
| `PUID` / `PGID` | `1000` / `1000` | 容器内运行用户与数据目录属主；设成 NAS 上拥有共享文件夹的用户的 UID/GID（SSH 执行 `id` 查看） |
| `TZ` | `Asia/Shanghai` | 容器时区 |
| `POKEPRINT_IMAGE` | `ghcr.io/hanlu1215/makepokemon:latest` | 可选：覆盖 `docker-compose.yml` 拉取的镜像（私有仓库 / 指定版本） |
| `POKEPRINT_ALLOWED_HOSTS` | `*` | 允许的 Host 头。`*` 方便用任意 NAS IP / 主机名访问；可改为 `192.168.1.50,nas.local`（或你的反代域名）加强 DNS Rebinding 防护 |
| `POKEPRINT_DATA_PATH` / `POKEPRINT_OUTPUT_PATH` | `./data` / `./output` | 可选：数据与输出目录在宿主机上的位置（绝对路径或相对 compose 文件） |
| `ENABLE_ONLINE_PROVIDERS` | `true` | 设为 `false` 完全离线运行（仅已缓存卡牌 / 手动上传） |
| `CARDCORPUS_ENABLED` | `true` | 是否启用 CardCorpus 简体中文卡库（优先数据源，无需 Key） |
| `CARDCORPUS_HD_IMAGES` | `true` | 是否自动匹配 PokeInvest 高清简中卡图；设为 `false` 只用 CardCorpus 自带图片 |
| `CARDCORPUS_BASE_URL` / `CARDCORPUS_IMAGE_CDN` / `POKEINVEST_BASE_URL` / `POKEINVEST_IMAGE_BASE_URL` | 官方地址 | 可选：替换为镜像 / 反向代理地址（网络访问不稳定时使用） |
| `SCRYDEX_API_KEY` / `SCRYDEX_TEAM_ID` / `SCRYDEX_LANGUAGE` | 空 | Scrydex 凭证与可选语言范围（仅后端读取，不进入镜像层；`.env` 建议 `chmod 600`） |
| `POKEMONTCG_API_KEY` | 空 | PokemonTCG 兼容数据源的可选 Key |

> 桌面端 `start.bat` 仍然只绑定 `127.0.0.1` 并只接受本机 Host；NAS 部署通过容器的 `POKEPRINT_HOST=0.0.0.0` 与 `POKEPRINT_ALLOWED_HOSTS` 开放局域网访问。

### 3.6 各 NAS 上的操作提示

拉取镜像的方式在各类 NAS 上都一样简单：

- **群晖 Synology（Container Manager）**：最省事是 SSH 登录后进入目标目录执行 3.1 的 `docker pull` + `docker run`，或在 Container Manager → 项目 → 新增 → 选择 `docker-compose.yml` 所在目录（或直接粘贴 YAML）→ 使用现有 `docker-compose.yml`（镜像会从 GHCR 拉取，无需构建）→ 启动。建议在 File Station 建好 `data`、`output` 子目录，并把 `.env` 里 `PUID` / `PGID` 设为你的群晖用户（常见首个用户为 `1026:100`）。
- **威联通 QNAP（Container Station）**：Container Station → 应用程序 → 创建 → 粘贴/上传 `docker-compose.yml`（或 SSH 使用 `docker compose pull && docker compose up -d`）；`PUID` / `PGID` 用 `id` 查看。也可以直接在 Container Station 中创建容器并填入镜像名与端口/卷/环境变量。
- **Unraid**：安装 Compose Manager 插件（或终端进入目录），先 `docker pull ghcr.io/hanlu1215/makepokemon:latest`；Compose 方式把 `.env` 里 `PUID=99`、`PGID=100`（nobody/users）通常适用。
- **TrueNAS SCALE**：通过 SSH `docker pull` 并运行，或在 Apps 中自定义 App 填写镜像名与挂载/环境变量（也可用 Compose）。
- **极空间 / 绿联 / 飞牛等**：在 Docker/Compose 功能中新建项目，粘贴 `docker-compose.yml` 内容（或选择拉取镜像方式）并设置端口、卷与环境变量即可。

### 3.7 局域网访问、安全与并发

- 应用**没有账号系统**：同一局域网内能打开页面的人都可以搜索、修改清单、导出 PDF 和上传图片。请仅在家庭/可信局域网使用，并在 NAS 防火墙上允许该端口的局域网访问；**不要直接在路由器上做端口转发暴露到公网**。确实需要外网访问时，请放在 NAS 反向代理后并加 HTTPS 与认证（Authelia、Cloudflare Access、VPN 等），同时把访问域名加入 `POKEPRINT_ALLOWED_HOSTS`。
- 所有使用者共享同一份 SQLite、卡牌缓存与输出记录；同一时刻多人编辑同一张清单会按“最后提交为准”。卡牌与图片缓存是公共的，重复下载会被去重。
- 上传图片限制（类型 / 15 MB / 像素上限 / 重新编码为 JPEG）与 API Key 仅后端读取等安全策略在容器中同样生效。
- 默认 `*` 允许任意 Host 头是为了兼容各种 NAS IP/主机名；如你的访问地址固定，请设置 `POKEPRINT_ALLOWED_HOSTS=192.168.x.x,nas.local` 以收紧校验。
- 镜像在 Actions 构建时不会注入任何 API Key；Key 只存在于 NAS 的 `.env` 或 `docker run -e` 中。

### 3.8 数据备份与从 Windows 迁移

- 备份：直接备份 NAS 上的 `./data` 与 `./output` 两个目录即可（包含数据库、缓存、手动上传图片、卡背、项目快照、导出的 PDF）。为了 SQLite 一致性，可先 `docker compose stop` 再复制，或使用 `sqlite3 data/pokeprint.db ".backup backup.db"`。
- 从 Windows 本地迁移数据：把本地的 `data/`（至少 `pokeprint.db`、`cards/`、`uploads/`、`back/`、`decks/`）和 `output/` 复制到 NAS 的对应目录，然后启动容器。卡牌缓存、打印清单、设置与上传图片都会继续可用；注意旧版数据库里 PDF 输出记录保存的是 Windows 本机绝对路径，迁移后历史导出记录的“打开/下载”可能找不到文件，重新导出一次即可生成新的有效记录（同一目录下的旧 PDF 文件本身仍在）。
- 清空数据：`docker compose down` 后删除 `data/` 内除 `.gitkeep` 外的内容与 `output/pdf/` 内容；或保留 `pokeprint.db` 只清缓存目录。

### 3.9 NAS 常见问题

- **`docker pull ghcr.io/hanlu1215/makepokemon:latest` 报 `denied` / `unauthorized`**：GHCR 包还是私有的。到 GitHub → Packages → makepokemon → Package settings 把 Visibility 改为 Public（或在 NAS 上 `docker login ghcr.io` 使用带 `read:packages` 的 PAT）。若 Actions 从未成功运行，先到仓库 Actions 页面查看构建日志并手动 Run workflow。
- **`no matching manifest for linux/arm64`**：说明拉到的镜像不是多架构构建产物；确认 Actions 运行的是最新 workflow（已配置 `linux/amd64,linux/arm64`），或本机用 `docker compose -f docker-compose.build.yml up -d --build` 构建。
- **启动后提示 Permission denied / sqlite readonly / 无法写入**：挂载目录对容器内用户不可写。把 `PUID` / `PGID` 改为该目录的属主（Synology 可在 File Station 查看/设置 ACL，或 SSH `chown -R 1026:100 data output`），再 `docker compose up -d`；临时可以加 `RUN_AS_ROOT=true` 环境变量跳过降权（不推荐长期使用）。
- **局域网打不开**：确认使用的是 `http://<NAS-IP>:<APP_PORT>`（不是 `127.0.0.1`），检查 NAS 防火墙 / 安全组是否放行该端口，以及容器状态是否 `healthy`。
- **返回 `Invalid host header`（400）**：你在 `POKEPRINT_ALLOWED_HOSTS` 里填了固定地址，但访问用的 IP/域名不在列表中；把它加进去（逗号分隔）或设为 `*`。
- **端口被占用**：在 `.env` 中修改 `APP_PORT=8010` 后 `docker compose up -d`。
- **更新镜像后没有变化**：`docker compose pull` 只拉取与本地不同的最新 `latest`；若使用固定标签需改 `.env` 的 `POKEPRINT_IMAGE`。`docker run` 方式则 `docker pull` → `docker rm -f pokeprint-studio` → 再执行 `docker run ...`（数据在挂载卷里不会丢）。
- **容器日志与健康检查**：`docker compose logs -f`；`docker inspect --format '{{.State.Health.Status}}' pokeprint-studio`；健康检查失败时先看日志中 `app.init_db` 与 uvicorn 的报错。

## 4. 使用流程

### 第 1 步：搜索并添加卡牌

页面左侧是搜索与结果，右侧是“当前打印清单”。

#### 3.1 搜索单张卡牌

- **卡牌名称**：只填名称即可模糊搜索（中文或英文，例如 `多龙巴鲁托ex`、`Latias ex`、`Pikachu ex`、`基本超能量`）。
- **系列代码 + 卡牌编号**：可以只填这两项精确定位（例如 `PRE` + `71`），也可以和名称一起填写。
- 点击 **搜索卡牌** 或直接按回车。下方“试试”快捷词可一键填入并搜索。
- 搜索默认**在线优先**（配置了在线数据源时每次搜索都会向数据源请求完整候选，图片仍复用本地缓存，不会重复下载）；断网或数据源失败时自动回退本地缓存，并在结果上方给出“数据源提示”。点击 **重新在线搜索** 可忽略缓存重新请求。
- 没有配置在线数据源时只搜索本地缓存。

**简体中文搜索与卡图（例如“友好宝芬”）：**

- **优先查询简体中文卡库**（`CardCorpusProvider`，CardCorpus 简中目录，约 13,000+ 张简中卡牌、141 个系列）：直接按简中卡名（`友好宝芬`、`多龙巴鲁托ex`、只输入一部分如 `宝芬` 也可以）、英文卡名（`Buddy-Buddy Poffin`）、官方中文系列代码（`CSV7C`、`CSV8C`、`CSV9.5C`、`SV-P`…）或系列中文名 + 编号检索；结果返回简中卡名、中文系列名、官方系列代码与编号、`简体中文` 语言标记。
- **卡图优先高清简中图**：自动把（系列代码 + 编号）匹配到 PokeInvest 公开的简中高清卡图镜像（来源图片本身常见 733×1024、866×1206、1124×1550 等；同一个卡组页面只请求一次并缓存 24 小时）。如果镜像没有该卡/该系列或暂时不可达，会自动回退到 CardCorpus 自带图片（部分老卡只有 300×418，属源站限制），并触发 30 秒熔断避免反复等待。
- **数据归属**：卡牌目录来自 CardCorpus（<https://cardcorpus.com>，CC BY 4.0），卡图来自 CardCorpus 与 PokeInvest 的公开图片地址，仅在本机缓存用于个人打印；卡图版权归宝可梦公司所有。
- **参考译名回退**：只有简中卡库和在线数据源都没有结果时，才查询内置的**简中参考译名表**（`app/zh_aliases.py`，例如 `友友宝芬` → `Buddy-Buddy Poffin`、`老大的指令` → `Boss's Orders`）。换算后的英文名仍会先命中简中卡库的英文名字段（所以 `友友宝芬` 仍能搜到简中“友好宝芬”），并在结果上方显示蓝色说明。参考译名表覆盖常见对战卡牌，并非完整的简中卡牌数据库；未收录的中文名会提示改用英文名或手动上传。“试试”快捷词中已包含 `友好宝芬`。
- 简中卡库未收录的卡牌（例如部分日文限定卡）才会回退到 Scrydex / PokemonTCG API（英文数据）；可在自己 `.env` 中配置 Scrydex。中文卡牌图片本身不受影响：加入清单、预览、PDF 都按图片原始比例排版。
- **为什么没有用 TCGdex？** 实测 TCGdex 的 `zh-cn` 目录只收录少量卡牌（约 870 张，且名称/图片实际是繁体中文内容）、图片仅 600×825，未覆盖大陆简中系列（如 CSV7C/CSV8C）；因此改用覆盖真实简中系列且图片更清晰的 CardCorpus + PokeInvest 组合。

每个搜索结果卡片显示：卡图、名称、系列名、系列代码 + 编号、语言、来源（简中卡库 CardCorpus / Scrydex / PokemonTCG API / 本地缓存）、按标准 63 × 88 mm 估算的有效 DPI，以及是否“已在清单 ×N”。

#### 3.2 加入打印清单

- 每个结果下方有“数量”输入框（1–99，默认 1）和 **加入清单** 按钮。
- 第一次添加时会自动创建项目（名称形如 `打印清单 12-18 19:07`），也可以从右上角“项目”中打开历史项目。
- 同一张卡（同一来源 + 同一卡牌 ID）重复加入会**合并数量**，不会出现重复行；已有自定义/手动上传图片的条目再次从搜索加入时，只增加数量，不会覆盖你上传的图片。
- 右侧清单中可点 `−` / `+` 调整份数（份数同时作用于打印份数），点垃圾桶会**立即移除该条目，不弹出确认框**（已缓存的卡牌图片不会被删除）；点 **下一步：确认打印清单** 进入第 2 步。
- 想一次清空整张清单：进入第 2 步点击顶部的 **清空清单**（会弹出一次确认以防误触）。
- 页面右上角 **新建空白清单** 会开始一张新清单（当前清单仍保留在项目历史中）。

#### 3.3 搜索不到高清资源？手动上传自己的图片

以下任一情况都会提示你上传高清图：

1. **搜索结果没有可用图片**（下载失败 / 数据源无图）或在线图片按 63 × 88 mm 估算**低于 300 DPI**（允许约 2% / 6 DPI 容差，即阈值约 294 DPI：标准 744 × 1039 px 与官方 733 × 1024 px / 约 296 DPI 不会被判低，600 × 825 px / 约 242 DPI 及更小图片仍会提示）：
   - 结果卡片显示黄色提示：`在线图片仅约 152 DPI，高清不足，可以自己上传高清图`（或 `没有可用的在线图片…`）；
   - 原来的“手动上传图片”按钮会高亮为 **上传高清图片替换**。
2. **任何搜索结果**（即使在线图达到 300 DPI）底部都有 **手动上传图片** 按钮，想用自制卡图 / 高清扫描件时可以随时替换。
3. **右侧打印清单**：低清条目显示 `低清` 标签、缺图条目显示 `缺图` 标签，并出现上传图标按钮；点击即可上传替换。
4. **第 2 步打印清单确认页**：对应条目的上传按钮会高亮为 **上传高清图**，条目缩略图与警告中也会显示当前有效 DPI。

上传规则：

- 支持 JPG / PNG / WEBP，最大 15 MB；后端会校验真实图片内容与像素上限，并**重新编码为 JPEG**保存到 `data/uploads/`（去掉元数据与任何嵌入内容）。
- **卡牌还不在清单里**：用你上传的图片创建一条状态为 `MANUAL`（手动图片）的条目，数量取该结果卡片上的“数量”，关联到原卡牌（之后从搜索再加同一张卡仍会合并数量）。
- **卡牌已在清单里**：只把你的图片替换为该条目的卡图并更新 DPI（**不会改变已有数量 / 打印份数**）；元数据仍保留，搜索结果的“已在清单”计数不变。
- 上传成功后结果卡片会变为绿色提示：`清单中已使用你上传的图片（W×H px，约 N DPI）`，按钮变为“重新上传图片”。
- 上传的图片会按原始宽高比放入 63 × 88 mm 卡位（留白居中，不拉伸）；如果上传的图片仍然低于 300 DPI，打印清单与导出前检查会继续显示分辨率提示，导出时需要确认。
- 搜索在线数据源找不到的卡牌，可以在页面底部展开 **找不到想要的卡？手动添加自定义卡牌**：**选择图片后，“卡牌名称”会自动填入图片文件名（去掉 .jpg / .jpeg / .png / .webp 扩展名）**，你可以直接修改成想要的名称；如果已手动改过名称，再次更换图片不会覆盖你填写的名称（清空名称后再选图片会重新按新文件名填入）。系列代码、编号可选，数量可设，点击“添加到打印清单”。相同名称 + 系列 + 编号的自定义卡再次添加时合并数量。

#### 3.4 中文卡牌

- 中文卡名可直接搜索（简体中文优先）；示例快捷词包含 `友好宝芬`、`多龙巴鲁托ex`、`基本超能量`。
- 搜索结果默认显示简中卡库 CardCorpus 的简体中文版本（中文卡名、中文系列名、官方系列代码与编号、简体中文本；卡图自动匹配高清简中图）。同一张卡的不同版本（普通、UR、不同系列、卡组版）会分别列出，由你挑选。
- 极少数卡牌在 CardCorpus 中暂缺中文译名（可能显示英文名）或其源图分辨率偏低；所有结果都会如实显示语言、来源与 DPI，低清时提示“上传高清图片替换”。
- 简中卡库未收录的卡牌会回退到 Scrydex / PokemonTCG API（英文数据）；也可以手动上传自己的图片。

### 第 2 步：确认打印清单

- 每条卡牌显示缩略图、解析 / 手动添加信息、状态、卡组数量（界面标签为“数量”）与“打印份数”、当前有效 DPI 与警告。
- 状态：`MATCHED` 已确认、`MANUAL` 手动图片、`AMBIGUOUS` 多候选待确认 / `NOT_FOUND` 未找到（主要出现在打开旧版导入的项目时，或图片尚未缓存的边界情况）、`SKIPPED` 已跳过。

| 操作 | 说明 |
| --- | --- |
| 数量 / 打印份数 | “数量”是该卡在清单中的总份数；“打印份数”是实际要打印的份数，设为 0 即暂不打印。减少“数量”时打印份数会自动收敛。 |
| 全部打印 / 全部不选 | 一键把所有条目的打印份数设为等于数量 / 设为 0。 |
| 上传高清图 / 更换图片 | 用本地图片替换当前卡图（条目变为“手动图片”），保留已有关联与份数。 |
| 候选 (N) | 查看并人工切换候选卡牌（主要针对多候选条目）。 |
| 重新搜索 | 针对该条重新查询在线结果（手动图片条目默认不会被批量重搜覆盖）。 |
| 移除 | 弹出确认后从打印清单移除该条目；不会删除已缓存的公共卡牌图片。 |
| 清空清单 | 顶部按钮，确认后清空打印清单中的全部条目（项目本身保留，缓存图片与已上传图片文件保留）；清单为空时该按钮自动禁用。 |
| 继续添加卡牌 | 回到第 1 步继续搜索；已添加的条目会保留在右侧清单中。 |

- 手动打印清单不会出现“卡组不是 60 张”的提示；只有旧版整套卡组项目仍保留该提醒。
- 不确定某项时可以把打印份数设为 0 暂不打印，不必删除。

### 第 3 步：打印设置与实时预览

左侧设置，右侧为与 PDF 同一套毫米坐标的实时预览（可切换正面 / 背面、翻页）：

- **纸张**：A4（210 × 297 mm）、A5（148 × 210 mm）、Letter（215.9 × 279.4 mm，可选）
- **卡牌尺寸**：默认 63 × 88 mm，可自定义（20–250 / 20–300 mm）
- **布局**：手动指定列数（1–12），行数按可用高度自动计算；列数超出纸张时自动收敛并给出提示
- **间距与边距**：横向间距、纵向间距（默认 3 mm）、最小页面边距（默认 5 mm）；网格始终在页面水平、垂直居中
- **裁切线**（默认开）：0.25pt 灰色细线，距卡牌边缘 0.8 mm、长 1.8 mm；间距过小或为 0 时会自动省略会碰到相邻卡牌的内侧刻度，绝不覆盖卡面、不改变卡牌尺寸
- **卡牌边框**（默认关）：沿卡位 63 × 88 mm 画 0.25pt 轮廓
- **打印范围**：显示当前已选张数，可“全部打印 / 全部不选 / 去打印清单调整”
- **卡背与双面打印**：
  - “卡背图”开关：启用卡背图片；“正反面打印”开关：在完整 PDF 中生成正反面交替的页面
  - 上传卡背（JPG / PNG / WEBP，自动重新编码为 JPEG 保存到 `data/back/`）
  - 翻转方向：**长边翻转**（纵向纸张，背面水平镜像）/ **短边翻转**（背面垂直镜像）
  - 背面水平偏移 / 垂直偏移（mm，**正值 = 在背面页上向右 / 向下移动**，仅作用于背面）
- **恢复默认排版**：恢复 A4、63 × 88、3 列、3 mm 间距、5 mm 边距、裁切开、边框关（保留卡背与偏移设置）
- 所有设置自动保存（右下角显示保存状态）；“下载校准测试页（含长边 / 短边对照）”会先保存再在新标签页生成 4 页校准 PDF。

#### 校准测试页怎么用

1. 打开 PDF，**单面打印全部 4 页**（第 1、3 页是相同的正面测试页，第 2 页按长边翻转镜像，第 4 页按短边翻转镜像，并应用当前偏移值）。
2. 将第 1 页与第 2 页**背靠背对着灯光**比对：卡位标签（A1、B1…）与中心十字线重合，说明你的打印机长边翻转方向与校准页一致；不重合则改用短边翻转。
3. 将第 3 页与第 4 页背靠背比对，同理验证短边翻转。
4. 若整体有固定偏差，用尺子量出偏移量并填入“背面水平偏移 / 垂直偏移”（正值向右 / 向下），重新下载校准页验证，直到重合。

### 第 4 步：导出 PDF

- 顶部汇总：打印卡牌数、总页面数、正面页数、背面页数、PDF 文件大小、排版参数。
- **导出前检查**（进入页面自动执行，可点“重新检查”）：
  - 有未完成匹配 / 未解析的待打印条目 → 阻止导出并逐条列出名称；
  - 已匹配但图片文件缺失 → 阻止导出（可回第 1/2 步上传图片）；
  - 开启正反面打印但未启用卡背图 / 未上传卡背图 → 阻止导出；
  - 有效 DPI 低于建议值（默认 300 DPI，允许 2 DPI 的像素取整误差，标准 744 × 1039 px 不会误报）→ 必须勾选“我已知晓以上图片分辨率不足，仍要生成 PDF”后按钮才可用；如果你已在第 1/2 步上传了高清图，则按上传图片的实际像素计算，不再提示；
  - 图片比例与卡牌不一致（偏差 > 3%）→ 提示将按比例留白，不拉伸；
  - 旧版整套卡组项目不是 60 张、列数自动调整等 → 提示但不阻止。
- 生成按钮：**生成 PDF / 生成双面 PDF（正反面交替）**、**仅导出正面 PDF**、**仅导出背面 PDF**（背面按钮需要启用卡背图并已上传卡背）。
- 生成后自动下载，并显示“打开 PDF / 下载”与导出记录（保存在 `output/pdf/`，可再次打开、下载或重新生成）。
- **保存项目**：写入 `data/decks/deck_<id>.json` 快照并更新项目时间；项目本身一直自动保存在 `data/pokeprint.db` 中。
- **再次打开项目**：右上角“项目”按钮或“打开其他项目”，可打开历史项目、删除项目。删除项目会移除其数据库记录和已生成 PDF，但**不会删除 `data/cards/` 中已缓存的公共卡牌图片**（已上传的图片文件也保留）。

> **打印验收**：在 Adobe Acrobat Reader / Edge 等阅读器中选择“实际大小 / 100%”（不要选“适合页面”），用尺子测量应为 **宽 63 mm、高 88 mm**。

---

## 5. 手动高清上传的接口行为（实现说明）

- 新增接口：`POST /api/print-lists/{list_id}/items/from-card-manual`（`multipart/form-data`：`card_key`、`quantity`、`file`）。
- 后端先校验图片（扩展名 / Content-Type / 大小 / 真实解码 / 像素上限）并重新编码为 JPEG 保存到 `data/uploads/`，再写数据库：
  - 清单中**没有**关联该 `card_key` 的 `MATCHED` / `MANUAL` 条目 → 新建 `MANUAL` 条目，`match_strategy = "manual_upload"`，`matched_card_id` 仍指向该卡牌（保留身份用于后续合并与“已在清单”判断），`candidates_json = []`。
  - 清单中**已有**关联该卡牌的条目 → 仅把 `manual_image_path` 换成新上传图片、状态改为 `MANUAL`、更新匹配备注；数量与打印份数不变。
- 序列化时每条清单条目额外返回 `linked_card_key`（关联卡牌的 `source:card_id`），前端用它判断“已在清单 ×N”以及是否已使用手动图片。
- 第 2 步的普通“上传高清图 / 更换图片”接口 `POST /api/decks/{id}/items/{item_id}/manual-image` 同样保留卡牌关联（不再清空 `matched_card_id`），因此第 1 步搜索页也能正确显示“清单中已使用你上传的图片”。
- 导出前的低分辨率检查始终以**实际生效的图片**为准：手动上传的图片通过检查后，不再出现低分辨率确认框；如果上传的图片仍然不够清晰，会继续提示并按上传图片的真实像素计算 DPI。

---

## 6. 兼容能力：卡组文本解析与批量导入 API（旧版）

以下能力不再出现在主界面中，但代码与接口保留，供脚本调用或回归测试：

- `DeckParser`（`app/deck_parser.py`）与 `POST /api/decks/parse`、`POST /api/decks`：支持 PTCGL 格式文本、中英文名称、可选分类标题、重复行不合并、无名无编号条目标记待确认、60 张数量警告等。
- 示例文本：`examples/deck_sample.txt`（英文 60 张）与 `examples/deck_sample_zh.txt`（中文 60 张：宝可梦 18 / 训练家 32 / 能量 10），`GET /api/example-deck?lang=en|zh` 可读取。
- 由旧版导入创建的项目仍然可以在“项目”历史中打开；其中的多候选 / 未找到条目可在第 2 步用候选确认、上传图片、重新搜索或移除来处理。批量“重试未完成 / 重新搜索全部”按钮只在清单中存在 `AMBIGUOUS` / `NOT_FOUND` 条目时显示。

---

## 7. 数据源说明

### 统一接口

`app/providers/base.py` 定义 `CardDataProvider`（`is_configured` / `search`）与 `CardData` 字段：

`card_id, name, set_id, set_name, set_code, card_number, language, language_code, image_small, image_large, supertype, source, image_fallbacks`（数据库另含 `image_local_path, last_updated`；`image_fallbacks` 用于主图下载失败时依次回退）。

| 提供方 | 实现 | 说明 |
| --- | --- | --- |
| `CardCorpusProvider` | `app/providers/cardcorpus.py` | **首选在线数据源（简体中文）**。GET `https://pokemon.cardcorpus.com/v1/cards/zh-hans.json` 与 `sets/zh-hans.json`（无需 Key，目录缓存内存 + `data/cache/cardcorpus/` 7 天）；支持简中卡名/英文卡名/官方系列代码/编号/系列名过滤与相关性排序。卡图优先匹配 PokeInvest 公开简中高清图镜像 `https://www.pokeinvest.io/set/chinese-{code}` → `.../mirror/p/{hash}/1600.jpg`（按 系列+编号 映射，页面与映射缓存 24 小时，4 线程并行预取，熔断 120 秒），失败或未收录时回退到 CardCorpus `img.cardcorpus.com/s1/960/{picture}.avif` / `480` |
| `ScrydexProvider` | `app/providers/scrydex.py` | 简中卡库未收录时的回退数据源。GET `https://api.scrydex.com/pokemon/v1/cards`，请求头 `X-Api-Key` / `X-Team-ID`；可选语言前缀 `/pokemon/v1/{lang}/...`；先通过 `/expansions` 将系列代码解析为 `expansion.id`，再按 `expansion.id + number` 查询，并逐级回退到名称查询；返回结果在本地按代码/编号再次校验 |
| `PokemonTCGProvider` | `app/providers/pokemontcg.py` | 兼容性回退数据源（服务已进入弃用阶段，仅英文数据）。`set.ptcgoCode` + `number`，可选 `X-Api-Key` |
| `LocalProvider` | `app/providers/local.py` | 查询 SQLite 已缓存的卡牌，离线可用 |

默认顺序：`cardcorpus → scrydex（若配置）→ pokemontcg → local`。参考文档：CardCorpus <https://cardcorpus.com>（数据 CC BY 4.0，请保留署名）、Scrydex 文档 <https://scrydex.com/docs>、卡牌接口 <https://scrydex.com/docs/pokemon/cards>、PokemonTCG API <https://docs.pokemontcg.io/>。

> **关于 TCGdex（<https://tcgdex.dev/>）**：实测其 `zh-cn` 目录仅有约 870 张卡牌（远少于 CardCorpus 的 13,483 张），多数为繁体内容/繁体卡图，图片仅 600×825（约 242 DPI），且没有 CSV7C/CSV8C 等大陆简中系列；无法满足“简中 + 高清”的需求，因此没有作为数据源接入。

### 请求与错误处理

- 每个请求有超时（默认 15s；CardCorpus 目录下载至少 30s）、有限重试（默认 2 次，指数退避）、429 时尊重 `Retry-After`（上限 10s）。
- 供应商级最小请求间隔用于限流（Scrydex / PokemonTCG 250ms，CardCorpus 默认 400ms）。
- 401/403 立即报认证/订阅错误不重试；5xx/超时重试后报“暂时不可用”；400/422 回退到更简单的查询语法。
- 短时间内反复失败的在线供应商会进入 30 秒熔断，避免离线时反复等待；错误信息作为“数据源提示”显示在搜索结果上方。
- 单卡搜索接口（`/api/cards/search`）默认在线优先（`refresh=1`），断网或数据源失败时回退本地缓存；`refresh=0` 可走缓存优先路径；界面上的“重新在线搜索”强制 `refresh=1`。下载结果缩略图时最多 4 个并发请求，减少等待时间。
- 图片只从数据源返回的 `http(s)` 地址下载（CardCorpus 的 AVIF 与 PokeInvest 图片地址按公开规则构造，从不编造）；下载后校验大小（≤25 MB）、格式解码、边长与像素总量；JPEG/PNG 原样写入，其他格式（AVIF、WEBP 等）重新编码为 JPEG（质量 95，显著减小 PDF 体积）；主图失败时按 `image_fallbacks` 回退。同一张卡（`source:card_id`）只下载一次，文件名由确定性哈希生成。
- 语言覆盖范围完全取决于各数据源实际返回内容；`SCRYDEX_LANGUAGE` 留空即为未限定语言接口，多语言候选会同时展示并交给人工选择。

---

## 8. PDF 规格与验收

| 项目 | 数值 |
| --- | --- |
| A4 | 210 × 297 mm |
| 标准卡牌 | 63 × 88 mm（严格保持；图片保持原始宽高比，不足处居中留白，绝不非等比拉伸） |
| 默认布局 | 3 列 × 3 行 = 9 张 / 页；横向间距 3 mm、纵向间距 3 mm |
| 默认网格 | 195 × 270 mm；剩余横向 15 mm、纵向 27 mm；左右边距 7.5 mm、上下边距 13.5 mm（水平、垂直居中） |
| 300 DPI 参考 | 约 744 × 1039 px（测试中 756 × 1056 为精确 63:88、304.8 DPI；官方 733 × 1024 px ≈ 295.5 DPI 在 2% 容差内视为达标，低于约 294 DPI 时提示） |
| 裁切线 | 0.25pt；偏移 0.8 mm、长 1.8 mm；只画在卡位外侧；不会与任何卡位矩形相交 |
| 卡牌边框 | 0.25pt，沿 63 × 88 mm 卡位矩形 |
| 双面 | 长边翻转：背面 `x' = 页面宽 − x − 卡宽`；短边翻转：`y' = 页面高 − y − 卡高`；再叠加背面偏移（正值向右 / 向下）；不满一页时背面只在与正面已占用卡位对应的位置放卡背 |
| 单位 | ReportLab `mm` 常量（72 / 25.4 pt）直接绘制，无像素换算 |

自动化测试使用 `pypdf` 解析生成 PDF 的 MediaBox 与内容流中的变换矩阵（`cm` + `Do`），把图片实际放置位置换算回毫米，逐张验证 63 × 88 mm、网格坐标、页面尺寸、9 张 1 页 / 10 张 2 页 / 60 张 7 页、双面镜像位置与偏移、裁切线开关及不覆盖卡面、图片比例保持等（见 `tests/test_pdf_engine.py` 与 `tests/pdf_helpers.py`）。浏览器完整流程导出的 PDF 也已用同样方式复核。

### 示例输出

`examples/` 中提供可直接打开检查的文件（均由真实排版引擎生成，使用合成示意卡面）：

- `sample_A4_3x3_front.pdf`：A4、9 张、63 × 88 mm、含裁切线（1 页）
- `sample_duplex_long_edge.pdf`：10 张 + 卡背、长边翻转、正反交替（4 页：正面 9+1，背面 9+1）
- `sample_calibration.pdf`：4 页校准测试页
- `deck_sample.txt` / `deck_sample_zh.txt`：兼容卡组解析的英文 / 中文 60 张示例文本

重新生成示例：`.venv\Scripts\python.exe scripts/generate_demo_pdf.py`。

---

## 9. 项目结构

```text
MakePokemon/
├─ app/
│  ├─ main.py            FastAPI 应用工厂、路由、安全中间件、异常处理
│  ├─ launch.py          本地启动器（127.0.0.1、自动开浏览器、PID 文件）
│  ├─ init_db.py         SQLite 初始化 CLI
│  ├─ config.py          Settings / .env / 路径
│  ├─ db.py              SQLAlchemy 模型：cards / decks / deck_cards / pdf_outputs
│  ├─ schemas.py         Pydantic 请求与打印设置校验
│  ├─ deck_parser.py     DeckParser（兼容能力的卡组文本解析）
│  ├─ image_utils.py     上传/下载图片的校验、重新编码与 /media URL 映射
│  ├─ matching_utils.py  名称/编号归一化、相似度、supertype 归一化
│  ├─ zh_aliases.py      简中卡名 → 英文卡名参考译名表（如 友好宝芬 → Buddy-Buddy Poffin）
│  ├─ card_matcher.py    CardMatcher（旧版批量导入使用的匹配器）
│  ├─ providers/
│  │  ├─ base.py         CardDataProvider / CardData / CardQuery / HttpProvider / 错误类型
│  │  ├─ cardcorpus.py   CardCorpusProvider（简中目录 + PokeInvest 高清卡图匹配）
│  │  ├─ scrydex.py      ScrydexProvider
│  │  ├─ pokemontcg.py   PokemonTCGProvider
│  │  ├─ local.py        LocalProvider
│  │  └─ service.py      CardService：搜索、缓存、并发图片下载、回退、熔断
│  ├─ deck_service.py    打印清单（项目）：单卡/自定义/高清上传添加、数量、移除、导出快照、序列化
│  ├─ layout.py          毫米布局计算（Python 与前端 utils.js 同步）
│  ├─ pdf_engine.py      preflight、ReportLab 排版、裁切线、双面、校准页
│  ├─ pdf_service.py     导出落盘与输出记录
│  └─ static/
│     ├─ index.html
│     ├─ css/styles.css
│     └─ js/{api.js, utils.js, app.js}
├─ tests/                154 个 pytest 用例
├─ examples/             示例 PDF 与兼容示例卡组文本
├─ scripts/generate_demo_pdf.py
├─ data/                 cards/ cache/ decks/ uploads/ back/（运行时生成数据）
├─ output/pdf/           导出的 PDF
├─ Dockerfile  docker-compose.yml  docker-compose.nas.yml  docker-compose.build.yml  docker/entrypoint.sh  .dockerignore
├─ .github/workflows/docker-publish.yml   GitHub Actions：多架构构建并推送 GHCR 镜像
├─ requirements.txt  start.bat  stop.bat  .env.example  README.md  pytest.ini  .gitattributes
```

> 数据表沿用 `decks` / `deck_cards` 命名：一张“打印清单”就是一个项目记录，`deck_cards` 是清单中的卡牌条目。

---

## 10. 本地数据与缓存

| 路径 | 内容 |
| --- | --- |
| `data/pokeprint.db` | SQLite：`cards`（卡牌库缓存）、`decks`（项目/打印清单）、`deck_cards`（清单条目）、`pdf_outputs` |
| `data/cards/` | 在线下载的公共卡牌图片缓存（**删除项目不会删除**） |
| `data/cache/` | 临时缓存目录（预留） |
| `data/decks/` | “保存项目”写入的 `deck_<id>.json` 快照 |
| `data/uploads/` | 手动上传并重新编码后的卡牌图片（搜索结果高清上传、清单内替换、自定义卡牌） |
| `data/back/` | 上传并重新编码后的卡背图片 |
| `output/pdf/` | 导出的 PDF（完整 / 仅正面 / 仅背面 / 校准页） |

> Docker/NAS 部署时，上表 `data/` 与 `output/` 分别对应容器内的 `/app/data` 与 `/app/output`，Compose 默认映射到项目目录下的 `./data` 与 `./output`。

- 离线工作：已缓存的卡牌和本地图片足以完成搜索、添加、排版和导出；可将 `.env` 中 `ENABLE_ONLINE_PROVIDERS=false` 或直接断网。
- 重置全部数据：停止服务后删除 `data/` 与 `output/` 中的文件（会丢失项目记录、缓存与手动图片）。
- 备份：复制 `data/` 与 `output/` 即可。

---

## 11. 主要 API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health`、`/api/config` | 健康检查；前端配置（不含任何密钥） |
| GET | `/api/cards/search` | 单卡搜索：`name`、`set_code`、`number`、`refresh`（默认 1 在线优先，0 允许缓存优先）；返回候选卡牌（含图片、`dpi`、`source`、`errors`）；中文名经参考译名换算时返回 `alias`（`original` / `alias` / `note`），否则 `null` |
| POST | `/api/print-lists` | 新建空白打印清单（`{name?}`） |
| POST | `/api/print-lists/{id}/items/from-card` | 从搜索结果添加卡牌（`card_key`、`quantity`）；同卡自动合并 |
| POST | `/api/print-lists/{id}/items/from-card-manual` | 为搜索结果**手动上传图片**（multipart：`card_key`、`quantity`、`file`）；未在清单则新增 `MANUAL` 条目，已在清单则只替换卡图 |
| POST | `/api/print-lists/{id}/items/custom` | 手动添加自定义卡牌（multipart：`name`、`set_code?`、`number?`、`quantity`、`file`） |
| DELETE | `/api/print-lists/{id}/items/{item_id}` | 从打印清单移除单条（第 1 步右侧清单直接调用，不弹确认） |
| DELETE | `/api/print-lists/{id}/items` | 清空打印清单全部条目（保留项目、缓存图片与上传文件） |
| GET | `/api/decks`、`/api/decks/{id}` | 项目/打印清单列表、详情（含条目、设置、布局、统计、输出记录） |
| PATCH/DELETE | `/api/decks/{id}` | 改名与合并打印设置 / 删除项目 |
| POST | `/api/decks/{id}/save` | 保存项目并写入 JSON 快照 |
| PATCH | `/api/decks/{id}/items/{item_id}` | 修改数量 / 打印份数 |
| POST | `/api/decks/{id}/items/bulk` | `all` 全部打印 / `none` 全部不选 / `update` 批量指定 |
| POST | `/api/decks/{id}/items/{item_id}/manual-image` | 为清单条目上传/替换图片（multipart，保留卡牌关联） |
| POST | `/api/decks/{id}/items/{item_id}/search`、`/confirm`、`/skip` | 单条重新搜索 / 人工确认候选 / 跳过 |
| POST | `/api/decks/{id}/match` | 批量重新匹配（旧版导入项目兼容） |
| POST | `/api/back-image` | 上传卡背图片 |
| POST | `/api/decks/{id}/preflight?mode=both\|front\|back` | 导出前检查、页数、低分辨率/比例/错误列表 |
| POST | `/api/decks/{id}/export` | 导出 PDF（`mode`、`allow_low_res`） |
| GET | `/api/decks/{id}/outputs`、`/api/outputs/{id}/file?inline=0\|1` | 导出记录 / 下载或内联打开 PDF |
| GET | `/api/decks/{id}/calibration.pdf` | 4 页校准测试页 |
| POST/GET | `/api/decks/parse`、`/api/decks`、`/api/example-deck?lang=en\|zh` | 旧版卡组文本解析/批量导入/示例文本（兼容保留） |

> 错误响应统一为 `{"detail": {"message": "...", ...}}`；导出被阻止时 `detail.code` 为 `pdf_blocked` 或 `low_res_ack_required`。服务仅监听 `127.0.0.1` 并校验 `Host` 头（`127.0.0.1` / `localhost`）。

---

## 12. 安全设计

- 服务仅绑定 `127.0.0.1`；`launch.py` 不接受外部主机参数；`TrustedHostMiddleware` 拒绝非本机 Host 头，降低 DNS Rebinding 风险。
- API Key 只存在于后端环境变量；`/api/config` 只返回是否已配置的布尔值；错误信息与前端日志不包含密钥。
- 图片上传限制：仅 `.jpg/.jpeg/.png/.webp`，校验 Content-Type 与扩展名、大小 ≤ 15 MB、边长 ≤ 10000、总像素 ≤ 3000 万；使用 Pillow 完整解码后**重新编码为纯 JPEG**（去除元数据与任何嵌入内容）再保存；损坏/伪造/超大文件返回 422。搜索结果、清单替换、自定义卡牌、卡背共用同一套校验流程。
- 上传的文本只在后端按纯文本解析，不写磁盘、不执行；大小限制 512 KB。
- 下载的图片和回传的 `/media/...` 路径只允许 `cards/`、`uploads/`、`back/` 白名单；输出 PDF 下载按数据库记录 ID 且校验路径位于 `output/` 内。
- 无需账号系统，不连接任何外部云端数据库。

---

## 13. 自动化测试

```bat
.venv\Scripts\python.exe -m pytest
```

当前 **154 个用例全部通过**：

- `tests/test_deck_parser.py`：兼容卡组解析（英文/中文、中文示例文件、空行与 BOM/CRLF、分类标题缺失、多位数数量、特殊名称、重复卡牌不合并、无系列编号待确认、非法输入、60 张警告、中文训练家/能量关键词优先级）。
- `tests/test_card_matcher.py`：旧版匹配器（唯一匹配、多候选不自动选择、名称不一致、各级优先级回退、缺少编号强制确认、模糊匹配多候选、去重、错误透传）。
- `tests/test_providers.py`：Scrydex 映射/认证头/语言范围/400 回退/403/5xx 重试/429/超时、PokemonTCG 映射与回退、LocalProvider。
- `tests/test_cardcorpus_provider.py`：简中卡库搜索（简中名/部分名/英文名/官方系列代码+编号/系列中文名/特典卡编号归一化）、简中字段与 `image_fallbacks`、PokeInvest 系列页解析（表格、懒加载网格、官方普通版优先于特殊变体、特典卡编号）、系列代码→slug 映射、高清图匹配失败/站点不可达时回退 CardCorpus 并触发熔断、目录内存与磁盘缓存、网络失败无缓存报错、PokeInvest 每系列只请求一次、经 CardService 完整落库与图片缓存。
- `tests/test_card_service.py`：在线搜索落库、图片下载缓存与去重、缓存命中、强制刷新不重复下载、图片缺失/非法/超大拒绝、WEBP 转 JPEG、主图失败按 `image_fallbacks` 回退、离线回退与熔断、默认供应商顺序（cardcorpus → scrydex → pokemontcg）、手动图片与上传校验。
- `tests/test_pdf_engine.py`：A4 布局、A5 自动列数、Letter 行数、1/9/10/60 张分页、相同卡多份展开、实际 PDF 坐标 63 × 88 mm、图片比例保持（方形/细长图）、744 × 1039 DPI 容差、低分辨率确认、裁切线开关与不覆盖卡面（含 0 间距）、边框开关、未完成/缺图阻止、跳过、手动图、长边/短边双面、偏移、仅正/背面、A5/自定义尺寸 PDF、4 页校准页。
- `tests/test_config.py`：默认仅回环 / 本机 Host、`POKEPRINT_HOST` 与 `POKEPRINT_ALLOWED_HOSTS` 环境变量解析（含 `*`、逗号分隔、空白与空值回退）。
- `tests/test_zh_aliases.py`：CJK 识别、译名规范化、友好宝芬 / 友友宝芬 → Buddy-Buddy Poffin 及常见训练家 / 宝可梦 / 能量的译名映射、未知名称无映射。
- `tests/test_api.py`：配置/隐藏密钥、Host 校验、旧版解析与匹配全流程、**单卡搜索接口**（名称 / 系列+编号 / 多候选 / 在线优先与缓存回退 / 无结果 / 参数校验 / DPI 计算）、**简中译名搜索回退**（友好宝芬 / 友友宝芬 → Buddy-Buddy Poffin、中文名+英文系列编号、中文名+中文系列编号去掉限定的重试、`alias` 字段、未知中文名无别名、图片不重复下载）、**手动打印清单**（空白清单、从搜索添加与合并、自定义卡牌、数量与打印份数、全部打印/全部不选、移除、**清空清单**（保留项目与缓存/上传文件、幂等、404、清空后可继续添加）、预检与导出、删除保留公共缓存、JSON 快照、重启持久化）、**低清卡牌手动上传高清图**（新增 MANUAL、已存在仅替换不改份数、再次从搜索添加仍合并且保留手动图、普通图片接口保留关联、预检不再要求低分辨率确认、非法上传校验、导出）、卡背上传、上传大小限制、完整导出/下载/校准页流程、**可配置的局域网 Host 白名单**（默认拒绝外部 Host；`*` 接受 NAS IP/主机名；指定列表只放行列出的地址）。

---

## 14. 常见问题

- **搜索到的在线图只有 152 DPI（或没有图）怎么办？** 在搜索结果卡片上点高亮的“上传高清图片替换”，或在右侧清单点上传图标，选择自己的高清图；上传后按新图实际像素计算 DPI（建议 300 DPI 以上，例如 63 × 88 mm 对应约 744 × 1039 px 以上），导出前检查不再提示低分辨率。
- **简中卡图和名称是从哪里来的？为什么有的老卡/卡组卡图只有 300 px？** 名称/系列/编号来自 CardCorpus 简体中文目录（13,483 张），卡图优先来自 PokeInvest 的简中高清镜像，镜像没有时回退到 CardCorpus 源图。部分早期卡牌、卡组/礼盒卡在源站本身只有 300×418 或 400×547 的图片，无法凭空变清晰；这类结果会如实显示低 DPI 提示，可点“上传高清图片替换”。
- **在线搜索很慢 / 加载很久？** 首次搜索需要下载约 5 MB 简中目录与对应系列页面，之后目录缓存 7 天、系列图片映射缓存 24 小时；可在 `.env` 中设置 `CARDCORPUS_HD_IMAGES=false` 跳过 PokeInvest 高清镜像（只用 CardCorpus 图片），或用 `CARDCORPUS_BASE_URL` / `POKEINVEST_*` 指向可访问的镜像/反向代理。完全离线时设 `ENABLE_ONLINE_PROVIDERS=false` 只用本地缓存。
- **为什么没用 TCGdex？** TCGdex 的简中（`zh-cn`）目录只有约 870 张、内容是繁体且图片仅 600×825，覆盖不了 CSV7C/CSV8C 等大陆简中系列；故改用 CardCorpus + PokeInvest。
- **上传了高清图后，再加同一张卡会覆盖我的图吗？** 不会。同一张卡再次从搜索加入只增加数量；在搜索结果再次上传图片会替换卡图但不改变份数。
- **想只打印清单里的几张卡怎么办？** 在第 2 步把不想打印的条目“打印份数”设为 0，或直接“移除”；也可用“全部不选”后只给需要的条目填份数。不满一页会自动拼在同一张纸上。
- **`start.bat` 提示找不到 Python**：安装 Python 3.12+ 并勾选 *Add python.exe to PATH*；重新打开命令行后重试。
- **端口 8000 被占用**：运行 `stop.bat`；或在 `.env` 中设置 `POKEPRINT_PORT=8010` 后重启，访问 `http://127.0.0.1:8010`。
- **搜索没有结果**：可以尝试只输入名称的一部分、核对系列代码与编号、点“重新在线搜索”；简中卡库优先且无需 Key，若仍没有结果会回退 Scrydex / PokemonTCG（英文数据）或本地缓存；确认数据库没有这张卡时请用“手动添加自定义卡牌”上传图片。
- **简中名称能搜吗（比如“友好宝芬”）？** 能。搜索会优先查 CardCorpus 简中卡库，直接返回简体中文卡名、系列、编号与高清简中卡图（例如 `友好宝芬` 可搜到 CSV7C 177/204、258/204，CSV9.5C 167/208 等）；`多龙巴鲁托ex`、`皮卡丘` 等也可以直接搜。只有全部数据源都没有结果时，才按参考译名表把中文名换算成英文名再搜（如 `友友宝芬` → Buddy-Buddy Poffin），并在结果上方显示换算说明。参考译名表可在 `app/zh_aliases.py` 中扩展。
- **第 1 步右侧清单删除要点确认吗？** 不用，点垃圾桶立即删除。第 2 步顶部的“清空清单”会弹出一次确认以防误删整张清单。
- **自定义卡牌的名称怎么填？** 选择图片后会自动填入图片文件名（不带扩展名），可直接修改；手动改过的名称不会在更换图片时被覆盖。
- **Scrydex 返回 401/403**：检查 `SCRYDEX_API_KEY`、`SCRYDEX_TEAM_ID` 以及订阅是否有效；界面只显示“Scrydex 已配置”，不会暴露密钥内容。
- **导出的 PDF 尺寸不准**：请确认打印对话框选择“实际大小 / 100%”；PDF 内卡位严格为 63 × 88 mm（可用 `examples/` 示例或 pypdf 检查）。
- **双面打印背面错位**：先用第 3 步的校准测试页确认长边/短边翻转，再调整背面偏移（正值向右/向下）。
- **重置 / 清空数据**：停止服务后删除 `data/` 下的 `pokeprint.db`、各缓存文件夹内容与 `output/pdf/` 内容。

---

## 15. 版权提示

本工具不提供或内置任何受版权保护的卡牌图片。在线卡图来自 CardCorpus、PokeInvest 等公开数据源地址或你所配置的数据源，并仅缓存到本机用于个人打印；手动上传的图片仅保存在本机 `data/uploads/`；`examples/` 中的示例 PDF 使用程序生成的合成示意卡面，仅用于验证尺寸与排版。

- 卡牌目录数据：CardCorpus <https://cardcorpus.com>，CC BY 4.0（请保留署名“Card data from CardCorpus (cardcorpus.com)”）。
- 卡牌图片与名称版权归 The Pokémon Company、Nintendo、Creatures、GAME FREAK 及其授权方所有；本工具仅用于个人学习、收藏与打印，请勿用于商业用途或再分发卡图。
