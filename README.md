# sho.tsvc — 发种截图工具

给 PT 发种用的视频截图服务：浏览器里选片 → 看缩略图时间轴 → 点一下生成 1920 宽带字幕大图。
支持自动挑「有台词」的时刻、打包下载、多下载目录、首次启动自动生成密码。

> 专为「视频全在服务器上、不想下载几十 G 到本地、又需要带字幕截图」的场景设计。
> 不依赖播放器、不做转码，对 4K HEVC 也能秒出图。

---

## 功能

| 功能 | 说明 |
|---|---|
| 视频列表 | 扫描一个或多个下载目录，按修改时间排序，支持搜索 |
| 媒体信息 | 编码 / 分辨率 / 位深 / 体积 / 时长 / 字幕轨数量 |
| 缩略图时间轴 | 一次抽 N 张（默认 24），点击即选中该时间点 |
| 自动出图 | 一键出 3 张，自动吸附到最近一条字幕，保证画面有台词 |
| 指定时间出图 | 输入秒数或点缩略图，生成指定宽度的高清截图 |
| 字幕烧录 | 文本字幕（SRT/ASS/mov_text）烧进画面，支持指定语言轨 |
| 打包下载 | 一次导出该视频的全部截图 zip |
| 安全 | 登录密码、失败锁定、只读挂载、路径越界校验 |

**实测**：4K HEVC 44 分钟剧集，24 张缩略图 8 秒左右（3 线程 + 只解码关键帧），单张成品图 1–2 秒。

---

## 快速开始

### Docker Compose（推荐）

```bash
git clone https://github.com/cabbage1016/shotsvc.git
cd shotsvc
cp .env.example .env

# 至少改这两个：
#   DOWNLOADS_PATH  宿主机下载目录
#   SHOTS_PASSWORD  访问密码（留空则首次启动自动生成）
vi .env

docker compose up -d --build
docker compose logs -f        # 首次启动会打印自动生成的密码
```

浏览器打开 `http://<服务器IP>:38473/`。

### docker run

```bash
docker build -t shotsvc:latest .

docker run -d --name shotsvc --restart unless-stopped \
  -p 38473:8080 \
  -e SHOTS_PASSWORD=你的密码 \
  -v /srv/qbittorrent/downloads:/downloads:ro \
  -v /srv/shotsvc-data:/data \
  shotsvc:latest
```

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
| `PORT` | `8080` | 容器内监听端口 |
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

1. 左侧点一个视频 → 右侧显示编码、分辨率、时长、字幕轨
2. 字幕下拉框默认选中文轨（没有则选第一条文本字幕；图形字幕不可选）
3. 时间轴出现后，点任意缩略图把时间填进输入框
4. 点「按此时间出图」生成单张，或直接「自动出图」生成 3 张
5. 「打包 zip」一次下载该视频的全部截图

截图同时写入 `/data/cache/shots/<file-id>/`，可以直接从磁盘取。

---

## 实现说明

```
app.py      Flask 路由、登录、文件列表、缓存文件服务
shots.py    ffmpeg 封装：probe / 字幕时间点 / 缩略图 / 单帧（含字体与滤镜处理）
config.py   环境变量解析、首次启动生成密码
templates/  单页界面（原生 JS，无构建步骤）
```

几个关键点：

- **字幕烧录**：`subtitles=文件:si=N:fontsdir=...:force_style='...'`。
  文件名含中文/空格会让滤镜解析失败，所以先建一个纯 ASCII 的软链再传给 ffmpeg。
- **时间点吸附**：先用 `ffprobe` 抓该字幕轨所有包的时间戳（一部剧通常几百到上千条），
  把等分时间点吸附到最近一条字幕上，容差 60 秒。
- **速度**：缩略图用 `-skip_frame nokey` 只解关键帧，再按 `THUMB_WORKERS` 并发；
  比逐帧解码快一个数量级。
- **缓存失效**：文件指纹 = 路径 + 体积 + mtime，替换文件后自动重抽。

---

## 常见问题

**为什么不做网页播放器直接截图？**
浏览器 `<video>` 不支持 MKV，也放不了 HEVC（4K 蓝光/流媒体几乎都是 HEVC），
服务端转码在无 GPU 的小机器上扛不住。所以用「缩略图时间轴」代替播放器。

**截图里字幕是方块？**
容器缺中文字体。本项目镜像已内置文泉驿；自己构建时确保装了 `fonts-wqy-microhei`，
或把 `FONTS_DIR` 指向其它字体目录。

**图形字幕（PGS/VobSub）为什么不能选？**
libass 只渲染文本字幕。PGS 需要另一套 overlay 流程，目前未实现，界面上会灰掉。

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

---

## English quickstart

A self-hosted screenshot tool for PT uploaders. Pick a video in the browser, browse a
thumbnail timeline, click to generate a 1920px screenshot with subtitles burned in.
Auto mode picks moments where a subtitle is actually displayed.

```bash
cp .env.example .env      # set DOWNLOADS_PATH and SHOTS_PASSWORD
docker compose up -d --build
```

Open `http://<host>:38473/`. If `SHOTS_PASSWORD` is empty, a random password is
generated on first start, saved to `/data/password` and printed in the container log.

---

## License

MIT
