# sho.tsvc — 发种截图工具

给 PT 发种用的视频截图服务：浏览器里选片 → 看缩略图时间轴 → 点一下生成 1920 宽带字幕大图。
支持自动挑「有台词」的时刻、打包下载、多下载目录、首次启动自动生成密码，
需要时还能顺手导出 MediaInfo / BDInfo 文本，发种时直接贴。

> 专为「视频全在服务器上、不想下载几十 G 到本地、又需要带字幕截图」的场景设计。
> 不依赖播放器、不做转码，对 4K HEVC 也能秒出图。

---

## 功能

| 功能 | 说明 |
|---|---|
| 视频列表 | 扫描一个或多个下载目录，按修改时间排序，显示体积/时长/分辨率，支持多关键词搜索 |
| 媒体信息 | 编码 / 分辨率 / 位深 / 体积 / 时长 / 字幕轨数量 |
| 缩略图时间轴 | 网格铺开、每格带时间标签，无横向滚动；按需生成（12/24/36 张），点击即选中该时间点 |
| 自动出图 | 一键出 N 张，**默认不带字幕**；字幕可选「自动挑中文」或指定轨，指定其中几张烧录（吸附到有台词的时刻） |
| 指定时间出图 | 输入秒数或点缩略图，生成指定宽度的高清截图 |
| 字幕烧录 | 文本字幕（SRT/ASS/mov_text）烧进画面，支持指定语言轨 |
| 图形字幕 | 蓝光原盘的 PGS 位图字幕也能烧进画面 |
| 原盘目录 | 识别 `BDMV/STREAM/*.m2ts`，自动只列出体积最大的主片 |
| 媒体信息导出 | 点「媒体信息」取 MediaInfo 文本；蓝光原盘再给一份 BDInfo 版式报告（盘信息 / 播放列表 / 流参数 / 文件表），可复制或下载 .txt |
| 打包下载 | 一次导出该视频的全部截图 zip，`▾` 里可选附带媒体信息文本 |
| 安全 | 登录密码、失败锁定、只读挂载、路径越界校验 |

**实测**：4K HEVC 44 分钟剧集，24 张缩略图 8 秒左右（3 线程 + 只解码关键帧），单张成品图 1–2 秒。

**镜像体积**：基于 Alpine，约 310 MB（Debian 版同样功能要 850 MB——Debian 的 ffmpeg 会通过
libplacebo 拖进 mesa + LLVM 约 210 MB，而截图完全用不到那些）。

---

## 快速开始

两种方式，**不需要 clone 代码**也能跑。

### 方式一：直接用现成镜像（推荐）

镜像已发布在 GitHub Container Registry，支持 `linux/amd64` 和 `linux/arm64`（树莓派 / ARM 小主机可用）：

```bash
docker run -d --name shotsvc --restart unless-stopped \
  -p 38473:38473 \
  -e SHOTS_PASSWORD=你的密码 \
  -v /path/to/downloads:/downloads:ro \
  -v shotsvc-data:/data \
  ghcr.io/cabbage1016/shotsvc:latest
```

打开 `http://<服务器IP>:38473/` 即可。

### 方式二：Docker Compose

不需要 clone 仓库，把下面内容存成 `compose.yaml` 就行：

```yaml
services:
  shotsvc:
    image: ghcr.io/cabbage1016/shotsvc:latest
    container_name: shotsvc
    restart: unless-stopped
    ports:
      - "38473:38473"
    environment:
      TZ: Asia/Shanghai
      # 留空 = 首次启动自动生成，用 docker compose logs 查看
      SHOTS_PASSWORD: "换成你自己的密码"
      DOWNLOAD_DIRS: /downloads
    volumes:
      # 冒号左边改成你自己的下载目录，ro 表示容器只读
      - /srv/qbittorrent/downloads:/downloads:ro
      - ./data:/data
```

```bash
mkdir -p shotsvc && cd shotsvc
vi compose.yaml          # 粘上面内容，改两个地方：密码、下载目录

docker compose up -d
docker compose logs -f   # 看启动日志（含自动生成的密码）
```

就这两步，浏览器打开 `http://<服务器IP>:38473/`。

> 想固定版本把 `latest` 换成 `:2.2.0`；想一起跑 qB 和 Vertex，可以在同一个 `compose.yaml` 里加服务，用容器名互联。
>
> 仓库里那份 `docker-compose.yml` 支持 `.env` 变量（`DOWNLOADS_PATH`、`WEB_PORT` 等），适合 clone 下来长期维护的场景；上面这份是给“只想跑起来”的人准备的最小配置。

### 方式三：从源码构建

改过代码、或想自己编译一份时：

```bash
git clone https://github.com/cabbage1016/shotsvc.git
cd shotsvc
docker compose up -d --build
```

首次构建约 2–3 分钟（要装 ffmpeg 和中文字体）。

### 在服务器上迭代

把仓库放在服务器上，改完就地重建，不用回本地打包：

```bash
cd /srv/shotsvc
git pull
docker compose up -d --build     # 用源码构建，覆盖同名 image
```

想用发布好的镜像就 `docker compose pull && docker compose up -d`。
`.env` 里 `SHOTSVC_IMAGE` 决定 tag，密码、挂载目录也都在这个文件里（不进版本库）。

### 镜像说明

| 项目 | 值 |
|---|---|
| 镜像地址 | `ghcr.io/cabbage1016/shotsvc` |
| 架构 | `linux/amd64`、`linux/arm64` |
| 体积 | 约 310 MB 未压缩（拉取时约 120 MB） |
| 内置 | Alpine + Python 3.12、ffmpeg 7.x、libass、Flask、waitress、文泉驿正黑 |

可用标签：

| 标签 | 含义 |
|---|---|
| `latest` | main 分支最新构建 |
| `2.2.0` / `2.2` / `2` | 版本号，三种写法指向同一个镜像（`v2.2.0` 等价） |
| `sha-<commit>` | 对应 commit 前 7 位，适合锁死某个构建 |

固定版本更稳（避免自动升级引入变化）：

```bash
docker run -d --name shotsvc --restart unless-stopped \
  -p 38473:38473 \
  -e SHOTS_PASSWORD=你的密码 \
  -v /path/to/downloads:/downloads:ro \
  -v shotsvc-data:/data \
  ghcr.io/cabbage1016/shotsvc:v2.2.0
```

升级：

```bash
docker compose pull && docker compose up -d
# 或
docker pull ghcr.io/cabbage1016/shotsvc:latest && docker restart shotsvc
```

> 如果 `docker pull` 报 `denied`，说明包还是私有的：到仓库右侧 **Packages → shotsvc → Package settings → Change visibility → Public** 改一下就好（只需一次）。

不传 `SHOTS_PASSWORD` 时会自动生成，密码写在容器内 `/data/password`，启动日志里也会打印一次。

---

## 配置

全部通过环境变量控制，无需改代码。

| 变量 | 默认 | 说明 |
|---|---|---|
| `DOWNLOAD_DIRS` | `/downloads` | 视频目录，多个用冒号分隔；每个都要挂载进容器 |
| `SHOTS_PASSWORD` | 空 | 访问密码；空则读 `/data/password`，再空则自动生成 |
| `SHOTS_PASSWORD_FILE` | `/data/password` | 密码文件路径 |
| `DATA_DIR` | `/data` | 数据目录（密码、缓存） |
| `CACHE_DIR` | `$DATA_DIR/cache` | 缓存目录 |
| `PORT` | `38473` | 容器内监听端口 |
| `THUMB_COUNT` | `24` | 时间轴缩略图数量（1–60） |
| `THUMB_WORKERS` | `3` | 抽缩略图并发数 |
| `THUMB_WIDTH` | `320` | 缩略图宽度 |
| `SHOT_WIDTH` | `1920` | 成品图最大宽度（不会放大） |
| `SHOT_QUALITY` | `2` | JPEG 质量，1–31，越小越好 |
| `DEFAULT_SHOT_COUNT` | `3` | 「自动出图」默认张数 |
| `SUBTITLE_FONT` | `WenQuanYi Micro Hei` | 字幕字体名 |
| `SUBTITLE_FONT_SIZE` | `20` | 字幕字号 |
| `FONTS_DIR` | `/usr/share/fonts/truetype/wqy` | 字体目录（libass 用） |
| `LOGIN_MAX_FAILS` | `5` | 连续失败几次锁定 |
| `LOGIN_LOCK_SECONDS` | `60` | 锁定时长 |
| `TRUST_PROXY` | `0` | 在 Nginx/Caddy 反代后设为 1，按 X-Forwarded-For 识别 IP |
| `ENABLE_MEDIAINFO` | `1` | 是否提供 MediaInfo 导出 |
| `ENABLE_BDINFO` | `1` | 是否提供 BDInfo 报告（仅 `BDMV/STREAM` 结构有输出） |
| `MEDIAINFO_BIN` | `mediainfo` | mediainfo 可执行文件名或路径 |
| `BDINFO_CMD` | 空 | 有外部 BDInfo 命令行时填这里（如 `mono /opt/BDInfoCLI/BDInfoCLI.exe`），留空用内置解析 |
| `QB_URL` | 空 | 可选，右上角加个 qBittorrent 快捷入口 |
| `APP_NAME` | `发种截图工具` | 页面标题 |

### 多目录示例

```yaml
environment:
  DOWNLOAD_DIRS: /downloads:/downloads2
volumes:
  - /srv/qbittorrent/downloads:/downloads:ro
  - /mnt/disk2/media:/downloads2:ro
```

---

## 使用

1. 左侧点一个视频 → 右侧显示编码、分辨率、时长、字幕轨；列表里也直接标了体积、时长、分辨率，`↑`/`↓` 可上下切换
2. 字幕三选一：`无字幕` / `自动（中文字幕优先）` / 指定某条轨。「自动」按中文文本轨 > 第一条文本轨 > 第一条字幕轨挑
3. 「张数」是这次生成几张；「其中带字幕」决定其中几张烧字幕，选了字幕轨后默认全带，选「无字幕」时该下拉不可用
4. 时间轴区域点「生成 N 张缩略图」铺开，点任意一格把时间填进输入框；也可以直接手填 `90` / `1:30` / `1:23:45`。右上角 12/24/36 切换张数，「重抽」可重新生成
5. 「自动出图」一次生成 N 张；「按此时间出图」只出当前时间点那一张
6. 「媒体信息」弹出文本面板：MediaInfo 一栏是 `mediainfo` 的原始输出；如果是原盘目录，BDInfo 一栏是按 BDMV 结构生成的报告。两个标签页都能「复制」或「下载 .txt」
7. 「打包 zip」按当前视频出包；点右侧 `▾` 可选「含 MediaInfo / BDInfo」。结果区会显示本次张数与缓存目录，卡片支持下载和复制服务端路径

截图同时写入 `/data/cache/shots/<file-id>/`，媒体信息写入 `/data/cache/media/<file-id>/`，可以直接从磁盘取。

---

## 实现说明

```
app.py        Flask 路由、登录、文件列表、缓存文件服务
shots.py      ffmpeg 封装：probe / 字幕时间点 / 缩略图 / 单帧（含字体与滤镜处理）
media_info.py 媒体信息：mediainfo 输出 + BDMV 结构解析生成 BDInfo 版式报告
config.py     环境变量解析、首次启动生成密码
templates/    单页界面（原生 JS，无构建步骤）
```

几个关键点：

- **字幕烧录**：`subtitles=文件:si=N:fontsdir=...:force_style='...'`。
  文件名含中文/空格会让滤镜解析失败，所以先建一个纯 ASCII 的软链再传给 ffmpeg。
- **时间点吸附**：先用 `ffprobe` 抓该字幕轨所有包的时间戳（一部剧通常几百到上千条），
  把等分时间点吸附到最近一条字幕上，容差 60 秒。
- **速度**：缩略图用 `-skip_frame nokey` 只解关键帧，再按 `THUMB_WORKERS` 并发；
  比逐帧解码快一个数量级。
- **缓存失效**：文件指纹 = 路径 + 体积 + mtime，替换文件后自动重抽。
- **BDInfo 怎么来的**：BDInfo.exe 是 Windows 程序，Alpine 里跑不了。内置实现直接读
  `BDMV/PLAYLIST/*.mpls` 的 PlayItem（clip 名 / IN_time / OUT_time，45 kHz），挑
  「含主片且时长最长」的播放列表，再用 `ffprobe` 取主片的流参数，拼成 BDInfo 的字段顺序。
  解析任何一步对不上（坏文件、多 angle 变体）都退回「只按主 m2ts 出报告」，不会报错中断。
  要 100% 原版输出，把 `BDINFO_CMD` 指向外部 BDInfo CLI 即可。

---

## 常见问题

**为什么不做网页播放器直接截图？**
浏览器 `<video>` 不支持 MKV，也放不了 HEVC（4K 蓝光/流媒体几乎都是 HEVC），
服务端转码在无 GPU 的小机器上扛不住。所以用「缩略图时间轴」代替播放器。

**截图里字幕是方块？**
容器缺中文字体。本项目镜像已内置文泉驿；自己构建时确保装了 `fonts-wqy-microhei`，
或把 `FONTS_DIR` 指向其它字体目录。

**图形字幕（PGS）怎么截？**
PGS 是位图而且分段显示，直接 seek 到目标时刻经常拍不到字幕（seek 会跳过字幕显示包）。
所以对图形字幕改成「窗口采样」：从目标时刻前 8 秒开始连续解码 10 秒、按 1fps 采样，
再取离目标最近的那一帧。代价是每张图要解码 10 秒画面，4K 原盘大约 40–60 秒出图。
个别字幕条可能落在间隙里，用界面上的「按此时间出图」微调时间点即可。

**原盘（BDMV / ISO）怎么处理？**
`BDMV/STREAM/` 下几十个 m2ts 会自动收敛成体积最大的主片，花絮和菜单不显示。
ISO 镜像暂不支持，需要先挂载或解压。

**截图有黑边？**
目前不裁黑边。需要的话可以在 `shots.py` 的滤镜后面加 `cropdetect` 或 `crop=`。

**缓存会越来越大？**
会。`/data/cache/shots` 每张约 100–200KB，定期清理即可：

```bash
docker exec shotsvc rm -rf /data/cache/shots/*
```

**放在公网上安全吗？**
有密码 + 失败锁定，但仍是明文 HTTP。建议套一层 Caddy/Nginx 上 HTTPS，
或用防火墙只放行自己的 IP。

**BDInfo 报告和 BDInfo.exe 的输出一样吗？**
字段和版式对齐，但它是本工具按盘结构算出来的，不是 BDInfo.exe 的产物：
`Protection` 只看有没有 `AACS` 目录，多 angle 的播放列表会退回「主片」模式，
`Codec` 名称按 ffprobe 的编码/Profile 映射。发种够用；要原版输出就在镜像里装
mono + BDInfoCLI，把 `BDINFO_CMD` 指过去。

**媒体信息里的路径是什么？**
MediaInfo 的 `Complete name` 已经改写成相对下载根目录的路径（例如
`Movie.2020.1080p/Movie.2020.1080p.mkv`），不含服务器上的绝对路径，可以直接贴；
BDInfo 报告里不出现路径，只有 `00001.M2TS` 这类文件名。

---

## English quickstart

A self-hosted screenshot tool for PT uploaders. Pick a video in the browser, browse a
thumbnail timeline, click to generate a 1920px screenshot with subtitles burned in.
Auto mode picks moments where a subtitle is actually displayed.

Run the prebuilt image (no clone needed, amd64 + arm64):

```bash
docker run -d --name shotsvc --restart unless-stopped \
  -p 38473:38473 \
  -e SHOTS_PASSWORD=your-password \
  -v /path/to/downloads:/downloads:ro \
  -v shotsvc-data:/data \
  ghcr.io/cabbage1016/shotsvc:latest
```

Or build from source with `docker compose up -d --build`.

Open `http://<host>:38473/`. If `SHOTS_PASSWORD` is empty, a random password is
generated on first start, saved to `/data/password` and printed in the container log.

Images are published to GHCR automatically by `.github/workflows/docker.yml`
on every push to `main` (`latest`) and on `v*` tags (semver tags).

---

## 维护者：发布与更新镜像

镜像由 GitHub Actions 自动构建，不需要本地打包。

| 操作 | 结果 |
|---|---|
| push 到 `main` | 构建并推送 `latest`、`main`、`sha-xxxxxxx` |
| 打 tag（如 `v2.2.0`）后 push | 额外推送 `2.2.0`、`v2.2.0`、`2.2`、`2` |
| 提交 PR | 只构建验证，不推送 |
| 只改文档（`*.md` / `LICENSE` 等） | 不触发构建 |

发版流程（把版本号换成你要发的）：

```bash
git tag v2.2.0
git push origin v2.2.0
```

工作流定义见 `.github/workflows/docker.yml`，多架构构建用 QEMU + Buildx，
并用 GitHub Actions 缓存加速（冷启动约 7 分钟，命中缓存约 3 分钟）。

**首次发布后要手动改一次可见性**：仓库页 → Packages → shotsvc → Package settings
→ Change visibility → Public，否则别人 `docker pull` 会 403。

---

## License

MIT
