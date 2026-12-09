"""sho.tsvc —— 发种截图工具（Web 版）
从视频里按时间点截图，可选烧录字幕，自动吸附到有台词的时刻。
"""
import io
import json
import os
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from flask import (Flask, abort, jsonify, redirect, render_template, request,
                   send_file, send_from_directory, session, url_for)

import config
import media_info
import shots

app = Flask(__name__)
app.secret_key = config.SECRET_KEY

# 极简登录失败锁定：ip -> [失败次数, 解锁时间]
_fails = {}


def client_ip():
    if config.TRUST_PROXY:
        fwd = request.headers.get("X-Forwarded-For", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.remote_addr or "?"


def login_required(fn):
    def wrapper(*a, **kw):
        if not session.get("ok"):
            if request.path.startswith("/api/"):
                return jsonify(error="未登录"), 401
            return redirect(url_for("login"))
        return fn(*a, **kw)

    wrapper.__name__ = fn.__name__
    return wrapper


def resolve_video(raw):
    """只允许读取 DOWNLOAD_DIRS 下真实存在的视频文件。"""
    if not raw:
        abort(400, "缺少 path 参数")
    real = Path(raw).resolve()
    if not any(str(real).startswith(str(root) + os.sep) for root in config.DOWNLOAD_DIRS):
        abort(403, "路径不在允许的下载目录内")
    if not real.is_file():
        abort(404, "文件不存在")
    if real.suffix.lower() not in shots.VIDEO_EXTS:
        abort(400, "不是支持的视频格式")
    return real


@app.route("/login", methods=["GET", "POST"])
def login():
    ip = client_ip()
    fails, until = _fails.get(ip, [0, 0])
    if until > time.time():
        wait = int(until - time.time())
        return render_template("login.html", err="尝试次数过多，请 %d 秒后再试" % wait,
                               app_name=config.APP_NAME), 429

    err = ""
    if request.method == "POST":
        if request.form.get("password") == config.PASSWORD:
            _fails.pop(ip, None)
            session["ok"] = True
            session.permanent = False
            nxt = request.args.get("next") or url_for("index")
            return redirect(nxt if nxt.startswith("/") else url_for("index"))
        fails += 1
        if fails >= config.LOGIN_MAX_FAILS:
            _fails[ip] = [0, time.time() + config.LOGIN_LOCK_SECONDS]
            err = "失败次数过多，已锁定 %d 秒" % config.LOGIN_LOCK_SECONDS
        else:
            _fails[ip] = [fails, 0]
            err = "密码错误（还可尝试 %d 次）" % (config.LOGIN_MAX_FAILS - fails)
        time.sleep(0.4)
    return render_template("login.html", err=err, app_name=config.APP_NAME)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    return render_template("index.html", app_name=config.APP_NAME,
                           version=config.VERSION)


@app.route("/healthz")
def healthz():
    dirs = [{"path": str(p), "readable": os.access(p, os.R_OK)}
            for p in config.DOWNLOAD_DIRS]
    ok = all(d["readable"] for d in dirs)
    return jsonify(status="ok" if ok else "degraded", version=config.VERSION,
                   dirs=dirs), (200 if ok else 503)


@app.route("/api/info")
@login_required
def api_info():
    return jsonify({
        "app": config.APP_NAME,
        "version": config.VERSION,
        "roots": [str(p) for p in config.DOWNLOAD_DIRS],
        "thumb_count": config.THUMB_COUNT,
        "shot_width": config.SHOT_WIDTH,
        "default_shots": config.DEFAULT_SHOT_COUNT,
        "qb_url": config.QB_URL,
        "media": {"mediainfo": config.ENABLE_MEDIAINFO,
                  "bdinfo": config.ENABLE_BDINFO},
    })


@app.route("/api/files")
@login_required
def api_files():
    out = []
    for root in config.DOWNLOAD_DIRS:
        if not root.is_dir():
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in filenames:
                if Path(name).suffix.lower() not in shots.VIDEO_EXTS:
                    continue
                full = Path(dirpath) / name
                try:
                    st = full.stat()
                except OSError:
                    continue
                if st.st_size < 50 * 1024 * 1024:      # 忽略 50MB 以下的片段
                    continue
                out.append({
                    "path": str(full),
                    "name": name,
                    "rel": str(full.relative_to(root)),
                    "root": root.name,
                    "size": st.st_size,
                    "size_h": shots.human_size(st.st_size),
                    "mtime": st.st_mtime,
                })
    # BDMV/STREAM 里有几十个 m2ts（主片 + 花絮 + 菜单），只保留体积最大的主片
    m2ts_ext = (".m2ts", ".mts", ".m2t")
    biggest = {}
    for item in out:
        if item["name"].lower().endswith(m2ts_ext):
            folder = os.path.dirname(item["path"])
            if folder not in biggest or item["size"] > biggest[folder]["size"]:
                biggest[folder] = item
    out = [item for item in out
           if not item["name"].lower().endswith(m2ts_ext)
           or biggest.get(os.path.dirname(item["path"])) is item]

    out.sort(key=lambda x: -x["mtime"])
    return jsonify(files=out)


_probe_cache = {}


def cached_probe(real):
    """按「路径 + 体积 + mtime」缓存 probe 结果。"""
    st = os.stat(real)
    key = (str(real), st.st_size, int(st.st_mtime))
    if key not in _probe_cache:
        if len(_probe_cache) > 64:
            _probe_cache.clear()
        _probe_cache[key] = shots.probe(real)
    return _probe_cache[key]


@app.route("/api/probe")
@login_required
def api_probe():
    real = resolve_video(request.args.get("path"))
    info = cached_probe(real)
    return jsonify(info)


MEDIA_KINDS = {"mediainfo": media_info.mediainfo_text,
               "bdinfo": media_info.bdinfo_text}


def media_text(real, kind):
    """媒体信息按「路径 + 体积 + mtime」缓存在 /data/cache/media 下。

    文件名带版本号：报告格式随版本变化，升级后旧缓存不该继续生效。
    """
    fid = shots.file_id(real)
    cache = Path(config.CACHE_DIR) / "media" / fid / ("%s-%s.txt" % (kind, config.VERSION))
    if cache.is_file():
        return cache.read_text(encoding="utf-8")
    text = MEDIA_KINDS[kind](real)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(text, encoding="utf-8")
    return text


@app.route("/api/media")
@login_required
def api_media():
    real = resolve_video(request.args.get("path"))
    want = request.args.get("kind", "both")
    kinds = ["mediainfo", "bdinfo"] if want == "both" else [want]
    out = {"name": real.name, "bluray": media_info.bluray_layout(real) is not None,
           "texts": {}, "errors": {}}
    for kind in kinds:
        if kind not in MEDIA_KINDS:
            abort(400, "不支持的媒体信息类型")
        try:
            out["texts"][kind] = media_text(real, kind)
        except media_info.MediaInfoError as exc:
            out["errors"][kind] = str(exc)
        except Exception as exc:                   # noqa: BLE001
            out["errors"][kind] = str(exc)[-400:]
    return jsonify(out)


@app.route("/api/thumbs", methods=["POST"])
@login_required
def api_thumbs():
    body = request.get_json(force=True, silent=True) or {}
    real = resolve_video(body.get("path"))
    count = body.get("count") or config.THUMB_COUNT
    try:
        count = max(1, min(60, int(count)))
        data = shots.make_thumbs(real, count=count, force=bool(body.get("force")))
    except Exception as exc:                       # noqa: BLE001
        return jsonify(error=str(exc)), 500
    return jsonify(data)


def pick_sub(subs):
    """要带字幕但没指定轨道时挑一条：中文文本轨 > 第一条文本轨 > 第一条字幕轨。"""
    if not subs:
        return None
    zh = next((s for s in subs if s.get("text")
               and str(s.get("lang") or "").lower()[:3] in ("chi", "zho")), None)
    first_text = next((s for s in subs if s.get("text")), None)
    return zh or first_text or subs[0]


@app.route("/api/shot", methods=["POST"])
@login_required
def api_shot():
    body = request.get_json(force=True, silent=True) or {}
    real = resolve_video(body.get("path"))
    raw_si = body.get("si")
    auto = raw_si == "auto"
    si = None if raw_si in (None, "", -1, "-1", "none", "auto") else int(raw_si)
    try:
        t = float(body.get("time") or 0)
    except (TypeError, ValueError):
        return jsonify(error="时间格式不对"), 400
    info = cached_probe(real)
    if auto:
        pick = pick_sub([s for s in info["subs"] if s])
        si = pick["si"] if pick else None
    sub = next((x for x in info["subs"] if x["si"] == si), None) if si is not None else None
    image = bool(sub and sub.get("image"))
    try:
        return jsonify(shots.make_shot(real, t, si, image_sub=image,
                                       video_size=(info.get("width"), info.get("height"))))
    except Exception as exc:                       # noqa: BLE001
        return jsonify(error=str(exc)), 500


@app.route("/api/auto", methods=["POST"])
@login_required
def api_auto():
    body = request.get_json(force=True, silent=True) or {}
    real = resolve_video(body.get("path"))
    raw_si = body.get("si")
    auto = raw_si == "auto"
    si = None if raw_si in (None, "", -1, "-1", "none", "auto") else int(raw_si)
    n = int(body.get("n") or config.DEFAULT_SHOT_COUNT)
    n = max(1, min(20, n))
    try:
        sc = int(body.get("sub_count", 0))
    except (TypeError, ValueError):
        sc = 0
    sc = max(0, min(n, sc))
    if auto and sc == 0:
        sc = 1                          # 选了「自动」至少留一张带字幕

    info = cached_probe(real)
    duration = info["duration"]
    subs = [s for s in info["subs"] if s]

    if sc > 0 and si is None:
        pick = pick_sub(subs)
        si = pick["si"] if pick else None
    sub = next((x for x in subs if x["si"] == si), None) if si is not None else None
    image = bool(sc > 0 and sub and sub.get("image"))
    size = (info.get("width"), info.get("height"))
    plain_cues = []
    if sc > 0 and si is not None and not image:
        plain_cues = shots.cue_starts(real, si)
    cue_total = 0

    # 带字幕的张数均匀铺在 n 张里：0 张全不带，sc=n 张全带
    def with_sub(i):
        if sc >= n:
            return True
        return int(i * sc / n) != int((i + 1) * sc / n)

    jobs = []                          # (时间点, 该张是否带字幕)
    for i in range(n):
        target = duration * (i + 1) / (n + 1)
        ws = sc > 0 and with_sub(i)
        if ws and image:
            # 图形字幕只扫目标点附近，70GB 原盘整片读一次要一分钟
            cues = shots.image_cue_intervals(real, si, around=target) if si is not None else []
            cue_total += len(cues)
            t = shots.snap_to_image_cue(cues, target) if cues else round(target, 2)
        elif ws:
            t = shots.snap_to_cue(plain_cues, target) if plain_cues else round(target, 2)
        else:
            t = round(target, 2)
        jobs.append((t, ws))

    def _shot(job):
        t, ws = job
        return shots.make_shot(real, t, si if ws else None,
                               image_sub=image and ws, video_size=size)

    try:
        if len(jobs) > 1:
            with ThreadPoolExecutor(max_workers=min(3, len(jobs))) as pool:
                made = list(pool.map(_shot, jobs))
        else:
            made = [_shot(job) for job in jobs]
    except Exception as exc:                       # noqa: BLE001
        return jsonify(error=str(exc)), 500
    return jsonify(shots=made, cue_count=cue_total if image else len(plain_cues),
                   duration=duration, image_sub=image, sub_count=sc,
                   cache_dir=str(Path(config.CACHE_DIR) / "shots" / shots.file_id(real)))


@app.route("/api/zip", methods=["POST"])
@login_required
def api_zip():
    body = request.get_json(force=True, silent=True) or {}
    real = resolve_video(body.get("path"))
    fid = shots.file_id(real)
    src = Path(config.CACHE_DIR) / "shots" / fid
    if not src.is_dir():
        return jsonify(error="这个视频还没有生成任何截图"), 400

    buf = io.BytesIO()
    base = os.path.splitext(os.path.basename(real))[0]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for f in sorted(src.glob("*.jpg")):
            zf.write(f, f.name)
        if body.get("with_media"):
            for kind in ("mediainfo", "bdinfo"):
                try:
                    zf.writestr("%s_%s.txt" % (base, kind), media_text(real, kind))
                except media_info.MediaInfoError:
                    pass                    # 该项不可用（如非原盘没有 BDInfo）就跳过
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name="%s_shots.zip" % base)


@app.route("/cache/<path:sub>")
@login_required
def cache(sub):
    return send_from_directory(config.CACHE_DIR, sub, max_age=3600)


@app.errorhandler(403)
@app.errorhandler(404)
def _err(e):
    if request.path.startswith("/api/"):
        return jsonify(error=str(e)), e.code
    return render_template("login.html", err=str(e), app_name=config.APP_NAME), e.code


def banner():
    if config.GENERATED_PASSWORD:
        line = "=" * 56
        print(line)
        print(" 首次启动，已自动生成访问密码： %s" % config.PASSWORD)
        print(" 已保存到：%s" % config.PASSWORD_FILE)
        print(" 下次启动会自动读取，可用环境变量 SHOTS_PASSWORD 覆盖")
        print(line, flush=True)
    print("[%s] %s v%s | 视频目录: %s | 缓存: %s"
          % (time.strftime("%H:%M:%S"), config.APP_NAME, config.VERSION,
             ", ".join(str(p) for p in config.DOWNLOAD_DIRS), config.CACHE_DIR),
          flush=True)


if __name__ == "__main__":
    banner()
    port = int(os.environ.get("PORT", "38473"))
    try:
        from waitress import serve
        serve(app, host="0.0.0.0", port=port, threads=8,
              channel_timeout=900, connection_limit=200)
    except ImportError:
        app.run(host="0.0.0.0", port=port, threaded=True)
