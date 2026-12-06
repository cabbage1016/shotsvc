"""ffmpeg 相关：探测、字幕时间点、缩略图、单帧截图。"""
import hashlib
import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import config

VIDEO_EXTS = {
    ".mkv", ".mp4", ".avi", ".ts", ".m4v", ".mov", ".wmv",
    ".flv", ".webm", ".mpg", ".mpeg", ".rmvb", ".iso",
}
TEXT_SUB_CODECS = {"subrip", "ass", "ssa", "mov_text", "webvtt", "text"}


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


def _ffmpeg_link(path, fid):
    """给 ffmpeg 一个不含空格/中文的路径，避免滤镜解析出错。"""
    link = Path(tempfile.gettempdir()) / ("svc_%s.mkv" % fid)
    try:
        if link.is_symlink() or link.exists():
            link.unlink()
    except OSError:
        pass
    os.symlink(str(path), str(link))
    return str(link)


def cue_starts(path, si):
    rc, out, _ = run(["ffprobe", "-v", "error", "-select_streams", "s:%d" % si,
                      "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(path)])
    times = []
    for line in out.splitlines():
        line = line.strip().strip(",")
        if not line:
            continue
        try:
            times.append(float(line))
        except ValueError:
            continue
    return sorted(times)


def snap_to_cue(cues, t, tolerance=60.0):
    """把时间点吸附到最近一条字幕，保证画面里有台词。"""
    if not cues:
        return round(t, 2)
    for i, start in enumerate(cues):
        end = cues[i + 1] - 0.05 if i + 1 < len(cues) else start + 3.0
        if start <= t <= end:
            return round(start + 0.4, 2)
    best = min(cues, key=lambda s: abs(s - t))
    if abs(best - t) <= tolerance:
        return round(best + 0.4, 2)
    return round(t, 2)


def _subtitle_filter(link, si):
    style = ("force_style='FontName=%s,Fontsize=%d,Outline=2,Shadow=0.8,MarginV=30'"
             % (config.SUBTITLE_FONT, config.SUBTITLE_FONT_SIZE))
    fonts = ""
    if config.FONTS_DIR and config.FONTS_DIR.is_dir():
        fonts = ":fontsdir=%s" % config.FONTS_DIR
    return ("subtitles=%s:si=%d%s:%s,scale='min(%d,iw)':-2"
            % (link, si, fonts, style, config.SHOT_WIDTH))


def make_shot(path, t, si=None):
    fid = file_id(path)
    outdir = Path(config.CACHE_DIR) / "shots" / fid
    outdir.mkdir(parents=True, exist_ok=True)
    tag = "sub%d" % si if si is not None else "nosub"
    name = "%07.2f_%s.jpg" % (t, tag)
    out = outdir / name
    link = _ffmpeg_link(path, fid)

    if si is not None:
        cmd = ["ffmpeg", "-v", "error", "-ss", "%.2f" % t, "-copyts", "-i", link,
               "-frames:v", "1", "-vf", _subtitle_filter(link, si),
               "-q:v", str(config.SHOT_QUALITY), "-y", str(out)]
    else:
        cmd = ["ffmpeg", "-v", "error", "-ss", "%.2f" % t, "-i", link,
               "-frames:v", "1", "-vf", "scale='min(%d,iw)':-2" % config.SHOT_WIDTH,
               "-q:v", str(config.SHOT_QUALITY), "-y", str(out)]

    rc, _, err = run(cmd)
    if rc != 0 or not out.exists():
        raise RuntimeError((err.strip() or "截图失败")[-400:])

    return {"url": "/cache/shots/%s/%s" % (fid, name), "time": t,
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
