"""ffmpeg 相关：探测、字幕时间点、缩略图、单帧截图。"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import config

VIDEO_EXTS = {
    ".mkv", ".mp4", ".avi", ".ts", ".m4v", ".mov", ".wmv",
    ".flv", ".webm", ".mpg", ".mpeg", ".rmvb",
    ".m2ts", ".mts", ".m2t",           # 蓝光原盘 BDMV/STREAM
}
TEXT_SUB_CODECS = {"subrip", "ass", "ssa", "mov_text", "webvtt", "text"}
IMAGE_SUB_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle"}

# 图形字幕里，只有体积够大的包才是真正的字幕画面（小包是 epoch/clear 控制包）
IMAGE_CUE_MIN_BYTES = 800
# 图形字幕出现时刻相对 cue 起点的偏移，太靠前会截到还没显示的画面
IMAGE_CUE_OFFSET = 1.5


def human_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return "%.1f%s" % (n, unit)
        n /= 1024.0
    return "%.1fPB" % n


def file_id(path):
    """文件指纹：路径 + 体积 + 修改时间，文件被替换后缓存自动失效。"""
    st = os.stat(path)
    raw = "%s|%d|%d" % (path, st.st_size, int(st.st_mtime))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def run(cmd, timeout=180):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=timeout)
    return (p.returncode,
            p.stdout.decode("utf-8", "replace"),
            p.stderr.decode("utf-8", "replace"))


def _probe_json(path, args):
    rc, out, _ = run(["ffprobe", "-v", "error", "-of", "json"] + args + [str(path)])
    if rc != 0:
        return {}
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return {}


def probe(path):
    data = _probe_json(path, ["-show_format", "-show_streams"])
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    try:
        duration = float(fmt.get("duration") or 0)
    except ValueError:
        duration = 0.0

    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    subs = []
    for i, s in enumerate(x for x in streams if x.get("codec_type") == "subtitle"):
        tags = s.get("tags") or {}
        codec = s.get("codec_name", "")
        subs.append({
            "si": i,                       # subtitles 滤镜用的序号（从 0 开始）
            "index": s.get("index"),       # 容器内的全局 stream index
            "codec": codec,
            "lang": tags.get("language", ""),
            "title": tags.get("title", ""),
            "text": codec in TEXT_SUB_CODECS,
            "image": codec in IMAGE_SUB_CODECS,
        })

    return {
        "path": str(path),
        "name": os.path.basename(str(path)),
        "duration": round(duration, 2),
        "size": int(os.path.getsize(path)),
        "size_h": human_size(os.path.getsize(path)),
        "vcodec": video.get("codec_name", ""),
        "width": video.get("width"),
        "height": video.get("height"),
        "pix_fmt": video.get("pix_fmt", ""),
        "subs": subs,
    }


def probe_json(path, args=None):
    """原样返回 ffprobe 的 JSON，供媒体信息模块取完整字段。"""
    return _probe_json(path, list(args or ("-show_format", "-show_streams")))


def _ffmpeg_link(path, fid):
    """给 ffmpeg 一个不含空格/中文的路径，避免滤镜解析出错。

    并发出图时多个线程会同时用同一个文件，链接名必须唯一。
    """
    fd, link = tempfile.mkstemp(suffix=".mkv", prefix="svc_%s_" % fid)
    os.close(fd)
    os.unlink(link)                      # mkstemp 先建空文件，符号链接需要目标不存在
    os.symlink(str(path), link)
    return link


def cue_starts(path, si, image=False):
    """返回该字幕轨的可见时间点。

    文本字幕每条包就是一个 cue；图形字幕（PGS）里除了真正的画面包，
    还混着 epoch/clear 控制包，靠包体积把控制包滤掉。
    """
    rc, out, _ = run(["ffprobe", "-v", "error", "-select_streams", "s:%d" % si,
                      "-show_entries", "packet=pts_time,size",
                      "-of", "csv=p=0", str(path)])
    times = []
    for line in out.splitlines():
        parts = line.strip().split(",")
        if not parts or not parts[0]:
            continue
        try:
            t = float(parts[0])
        except ValueError:
            continue
        if image:
            try:
                size = int(parts[1])
            except (IndexError, ValueError):
                size = 0
            if size < IMAGE_CUE_MIN_BYTES:
                continue
        times.append(t)
    return sorted(times)


def image_cue_intervals(path, si, around=None, span=150):
    """图形字幕的可见区间 [(start, end), ...]。

    PGS 把每条字幕拆成若干包：体积大的那包是画面，随后的包是清除。
    只有取在「画面包 → 清除包」之间，截图里才会出现字幕。

    around 给定中心时间时只扫描该点前后 span 秒，70GB 原盘上能省掉整片扫描。
    """
    cmd = ["ffprobe", "-v", "error"]
    if around is not None:
        lo = max(0.0, around - span)
        cmd += ["-read_intervals", "%.1f%%%.1f" % (lo, around + span)]
    cmd += ["-select_streams", "s:%d" % si,
            "-show_entries", "packet=pts_time,size",
            "-of", "csv=p=0", str(path)]
    rc, out, _ = run(cmd)
    pkts = []
    for line in out.splitlines():
        parts = line.strip().split(",")
        if not parts or not parts[0]:
            continue
        try:
            pkts.append((float(parts[0]), int(parts[1] or 0)))
        except (ValueError, IndexError):
            continue
    pkts.sort()

    cues = []
    for i, (t, size) in enumerate(pkts):
        if size < IMAGE_CUE_MIN_BYTES:
            continue
        # 显示集后面紧跟的几字节小包只是「结束标记」，真正的清除包要晚 0.5s 以上
        end = t + 2.0
        for t2, size2 in pkts[i + 1:]:
            if t2 - t < 0.5:
                continue
            if size2 >= IMAGE_CUE_MIN_BYTES:
                end = t2
                break
            if size2 <= 64:
                end = t2
                break
        cues.append((t, min(end, t + 6.0)))
    return cues


def snap_to_image_cue(cues, t, tolerance=60.0):
    """把时间点落到某条图形字幕的显示区间中点。"""
    if not cues:
        return round(t, 2)
    for start, end in cues:
        if start <= t <= end:
            return round((start + end) / 2, 2)
    best = min(cues, key=lambda c: abs(c[0] - t))
    if abs(best[0] - t) <= tolerance:
        return round((best[0] + best[1]) / 2, 2)
    return round(t, 2)


def snap_to_cue(cues, t, tolerance=60.0, offset=0.4):
    """把时间点吸附到最近一条字幕，保证画面里有台词。"""
    if not cues:
        return round(t, 2)
    for i, start in enumerate(cues):
        end = cues[i + 1] - 0.05 if i + 1 < len(cues) else start + 3.0
        if start <= t <= end:
            return round(min(start + offset, end), 2)
    best = min(cues, key=lambda s: abs(s - t))
    if abs(best - t) <= tolerance:
        return round(best + offset, 2)
    return round(t, 2)


def _subtitle_filter(link, si):
    style = ("force_style='FontName=%s,Fontsize=%d,Outline=2,Shadow=0.8,MarginV=30'"
             % (config.SUBTITLE_FONT, config.SUBTITLE_FONT_SIZE))
    fonts = ""
    if config.FONTS_DIR and config.FONTS_DIR.is_dir():
        fonts = ":fontsdir=%s" % config.FONTS_DIR
    return ("subtitles=%s:si=%d%s:%s,scale='min(%d,iw)':-2"
            % (link, si, fonts, style, config.SHOT_WIDTH))


def _image_shot(path, t, si, width, height, out):
    """图形字幕（PGS/VobSub）截图。

    PGS 是分段显示的位图，直接 -ss 到目标时刻经常丢字幕（seek 会跳过显示包）。
    所以从 t-8s 开始连续解码 10 秒，按 1fps 采样，再挑出离 t 最近的那一帧。
    """
    start = max(0.0, t - 8.0)
    graph = ("[0:s:%d]scale=%d:%d[sub];[0:v:0][sub]overlay,"
             "fps=1,scale='min(%d,iw)':-2"
             % (si, width, height, config.SHOT_WIDTH))

    tmpdir = tempfile.mkdtemp(prefix="svc_frames_")
    try:
        pattern = os.path.join(tmpdir, "f_%02d.jpg")
        cmd = ["ffmpeg", "-v", "error", "-ss", "%.2f" % start, "-i", path,
               "-t", "10", "-filter_complex", graph,
               "-q:v", str(config.SHOT_QUALITY), "-y", pattern]
        rc, _, err = run(cmd, timeout=300)
        files = sorted(Path(tmpdir).glob("f_*.jpg"))
        if rc != 0 or not files:
            raise RuntimeError((err.strip() or "图形字幕截图失败")[-400:])
        idx = int(round(t - start))
        pick = files[min(idx, len(files) - 1)]
        shutil.move(str(pick), str(out))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def make_shot(path, t, si=None, image_sub=False, video_size=None):
    fid = file_id(path)
    outdir = Path(config.CACHE_DIR) / "shots" / fid
    outdir.mkdir(parents=True, exist_ok=True)
    tag = "sub%d" % si if si is not None else "nosub"
    name = "%07.2f_%s.jpg" % (t, tag)
    out = outdir / name
    if out.exists():
        return {"url": "/cache/shots/%s/%s" % (fid, name), "time": t, "path": str(out),
                "size": out.stat().st_size, "has_sub": si is not None, "cached": True}
    link = _ffmpeg_link(path, fid)

    try:
        if si is not None and image_sub:
            width, height = video_size or (config.SHOT_WIDTH, int(config.SHOT_WIDTH * 9 / 16))
            _image_shot(link, t, si, width, height, out)
        elif si is not None:
            cmd = ["ffmpeg", "-v", "error", "-ss", "%.2f" % t, "-copyts", "-i", link,
                   "-frames:v", "1", "-vf", _subtitle_filter(link, si),
                   "-q:v", str(config.SHOT_QUALITY), "-y", str(out)]
            rc, _, err = run(cmd)
            if rc != 0 or not out.exists():
                raise RuntimeError((err.strip() or "截图失败")[-400:])
        else:
            cmd = ["ffmpeg", "-v", "error", "-ss", "%.2f" % t, "-i", link,
                   "-frames:v", "1", "-vf", "scale='min(%d,iw)':-2" % config.SHOT_WIDTH,
                   "-q:v", str(config.SHOT_QUALITY), "-y", str(out)]
            rc, _, err = run(cmd)
            if rc != 0 or not out.exists():
                raise RuntimeError((err.strip() or "截图失败")[-400:])
    finally:
        try:
            os.unlink(link)
        except OSError:
            pass

    if not out.exists():
        raise RuntimeError("截图失败")

    return {"url": "/cache/shots/%s/%s" % (fid, name), "time": t, "path": str(out),
            "size": out.stat().st_size, "has_sub": si is not None}


def make_thumbs(path, count=None, force=False):
    count = count or config.THUMB_COUNT
    fid = file_id(path)
    outdir = Path(config.CACHE_DIR) / "thumbs" / fid
    meta = outdir / "info.json"

    if meta.exists() and not force:
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
            if data.get("count") == count:
                return data
        except (json.JSONDecodeError, OSError):
            pass

    info = probe(path)
    duration = info["duration"]
    if duration <= 0:
        raise RuntimeError("读不到视频时长，可能文件不完整")

    outdir.mkdir(parents=True, exist_ok=True)
    link = _ffmpeg_link(path, fid)

    def one(idx):
        t = duration * (idx + 0.5) / count
        out = outdir / ("%02d.jpg" % idx)
        cmd = ["ffmpeg", "-v", "error", "-skip_frame", "nokey",
               "-ss", "%.2f" % t, "-i", link, "-frames:v", "1",
               "-vf", "scale=%d:-2" % config.THUMB_WIDTH, "-q:v", "4",
               "-y", str(out)]
        rc, _, _ = run(cmd, timeout=90)
        if rc == 0 and out.exists():
            return {"url": "/cache/thumbs/%s/%s" % (fid, out.name),
                    "time": round(t, 2)}
        return None

    with ThreadPoolExecutor(max_workers=config.THUMB_WORKERS) as pool:
        results = list(pool.map(one, range(count)))

    items = [r for r in results if r]
    data = {"count": len(items), "duration": duration, "thumbnails": items,
            "file_id": fid}
    meta.write_text(json.dumps(data), encoding="utf-8")
    return data
