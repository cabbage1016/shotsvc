"""媒体信息：MediaInfo 文本 + 蓝光原盘 BDInfo 版式报告。

- MediaInfo：直接调 mediainfo 命令行（镜像里已装），输出就是发种时贴的那份文本。
- BDInfo：Linux/Alpine 上没有可运行的 BDInfo.exe，这里按 BDMV 的播放列表
  （PLAYLIST/*.mpls）+ ffprobe 自行拼一份 BDInfo 版式报告，字段顺序与
  BDInfo 对齐，可直接贴到种子里。需要真实的 BDInfo.exe 输出时，
  把 BDINFO_CMD 指向外部命令行即可优先使用。
"""
import os
import re
import shlex
import shutil
from pathlib import Path

import config
import shots


class MediaInfoError(RuntimeError):
    """取不到媒体信息（未启用、缺二进制、文件结构不支持）。"""


class NotBluRay(MediaInfoError):
    """不是 BDMV/STREAM 结构，没有 BDInfo 可言。"""


# ---------- 通用小工具 ----------

LANG_NAMES = {
    "eng": "English", "en": "English", "chi": "Chinese", "zho": "Chinese",
    "zh": "Chinese", "cmn": "Chinese", "yue": "Chinese", "jpn": "Japanese",
    "ja": "Japanese", "kor": "Korean", "ko": "Korean", "fre": "French",
    "fra": "French", "fr": "French", "ger": "German", "deu": "German",
    "de": "German", "spa": "Spanish", "es": "Spanish", "ita": "Italian",
    "it": "Italian", "rus": "Russian", "ru": "Russian", "por": "Portuguese",
    "pt": "Portuguese", "tha": "Thai", "th": "Thai", "may": "Malay",
    "msa": "Malay", "ms": "Malay", "ind": "Indonesian", "id": "Indonesian",
    "vie": "Vietnamese", "vi": "Vietnamese", "ara": "Arabic", "ar": "Arabic",
    "hin": "Hindi", "hi": "Hindi", "dut": "Dutch", "nld": "Dutch",
    "nl": "Dutch", "swe": "Swedish", "sv": "Swedish", "nor": "Norwegian",
    "nob": "Norwegian", "no": "Norwegian", "dan": "Danish", "da": "Danish",
    "fin": "Finnish", "fi": "Finnish", "pol": "Polish", "pl": "Polish",
    "cze": "Czech", "ces": "Czech", "cs": "Czech", "hun": "Hungarian",
    "hu": "Hungarian", "tur": "Turkish", "tr": "Turkish", "gre": "Greek",
    "ell": "Greek", "el": "Greek", "heb": "Hebrew", "he": "Hebrew",
    "ukr": "Ukrainian", "uk": "Ukrainian", "rum": "Romanian", "ron": "Romanian",
    "ro": "Romanian", "bul": "Bulgarian", "bg": "Bulgarian", "hrv": "Croatian",
    "hr": "Croatian", "srp": "Serbian", "sr": "Serbian", "slo": "Slovak",
    "slk": "Slovak", "sk": "Slovak", "slv": "Slovenian", "sl": "Slovenian",
    "est": "Estonian", "et": "Estonian", "lav": "Latvian", "lv": "Latvian",
    "lit": "Lithuanian", "lt": "Lithuanian", "ice": "Icelandic",
    "isl": "Icelandic", "is": "Icelandic", "per": "Persian", "fas": "Persian",
    "fa": "Persian", "tam": "Tamil", "ta": "Tamil", "tel": "Telugu",
    "te": "Telugu", "ben": "Bengali", "bn": "Bengali", "urd": "Urdu",
    "ur": "Urdu", "fil": "Filipino", "tl": "Filipino", "cat": "Catalan",
    "ca": "Catalan", "baq": "Basque", "eus": "Basque", "glg": "Galician",
    "gl": "Galician", "alb": "Albanian", "sqi": "Albanian", "mac": "Macedonian",
    "mkd": "Macedonian", "bos": "Bosnian", "bs": "Bosnian",
}

VIDEO_CODECS = {
    "h264": "MPEG-4 AVC Video", "hevc": "MPEG-H HEVC Video",
    "vc1": "VC-1 Video", "mpeg2video": "MPEG-2 Video",
    "mpeg4": "MPEG-4 Video", "av1": "AV1 Video", "vp9": "VP9 Video",
}
AUDIO_CODECS = {
    "dts": "DTS Audio", "truehd": "Dolby TrueHD Audio",
    "ac3": "Dolby Digital Audio", "eac3": "Dolby Digital Plus Audio",
    "aac": "AAC Audio", "flac": "FLAC Audio", "opus": "Opus Audio",
    "vorbis": "Vorbis Audio", "alac": "ALAC Audio", "mp3": "MPEG Audio",
    "lpcm": "LPCM Audio", "pcm_bluray": "LPCM Audio", "pcm_s16le": "LPCM Audio",
    "pcm_s24le": "LPCM Audio", "pcm_s32le": "LPCM Audio",
}
SUB_CODECS = {
    "hdmv_pgs_subtitle": "Presentation Graphics", "pgssub": "Presentation Graphics",
    "dvd_subtitle": "DVD Subtitles", "dvdsub": "DVD Subtitles",
    "dvb_subtitle": "DVB Subtitles", "subrip": "Text", "ass": "Text",
    "ssa": "Text", "mov_text": "Text", "webvtt": "Text", "text": "Text",
}


def _lang(code):
    c = (code or "").strip().lower()
    if not c or c in ("und", "unknown", "unk"):
        return "Unknown"
    return LANG_NAMES.get(c, code)


def _fps(rate):
    try:
        num, _, den = (rate or "").partition("/")
        num, den = float(num), float(den or 1)
        return num / den if den else 0.0
    except (TypeError, ValueError):
        return 0.0


def _hhmmssms(sec):
    ms = int(round(max(0.0, sec) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%d:%02d:%02d.%03d" % (h, m, s, ms)


def _duration(path):
    data = shots.probe_json(path, ["-show_format"])
    try:
        return float((data.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        return 0.0


# ---------- MediaInfo ----------

def mediainfo_text(path):
    """返回 mediainfo 的默认文本输出（发种时直接贴的那份）。"""
    if not config.ENABLE_MEDIAINFO:
        raise MediaInfoError("MediaInfo 未启用（ENABLE_MEDIAINFO=0）")
    exe = shutil.which(config.MEDIAINFO_BIN)
    if not exe:
        raise MediaInfoError("容器里没有 mediainfo，请重新构建镜像或改用其它镜像")
    rc, out, err = shots.run([exe, str(path)], timeout=300)
    text = out.strip()
    if rc != 0 or not text:
        raise MediaInfoError((err.strip() or "mediainfo 执行失败")[-400:])
    return _relative_paths(text, path) + "\n"


# mediainfo 会把命令行里的绝对路径原样写进 Complete name / Folder name，
# 直接贴到种子里会带出下载目录。这里换成相对下载根目录的路径。
_PATH_LINE = re.compile(r"^(Complete name|Folder name)(\s*:\s*).*$", re.M)


def _relative_paths(text, path):
    p = Path(path).resolve()
    rel = p.name
    for root in config.DOWNLOAD_DIRS:
        try:
            rel = p.relative_to(Path(root).resolve()).as_posix()
            break
        except ValueError:
            continue
    folder = rel.rsplit("/", 1)[0] if "/" in rel else "."

    def repl(m):
        value = rel if m.group(1) == "Complete name" else folder
        return m.group(1) + m.group(2) + value

    return _PATH_LINE.sub(repl, text)


# ---------- BDInfo ----------

def bluray_layout(path):
    """视频位于 <disc>/BDMV/STREAM/ 下时返回 (bdmv_dir, disc_root)。"""
    p = Path(path).resolve()
    if p.parent.name.upper() != "STREAM":
        return None
    bdmv = p.parent.parent
    if bdmv.name.upper() != "BDMV":
        return None
    return bdmv, bdmv.parent


def _mpls_playitems(mpls):
    """解析 MPLS 里的 PlayItem 列表：[(clip_id, in_sec, out_sec), ...]。

    字段偏移依据 BluRay 结构定义：playitem 内 Length(2) / ClipName(5) /
    CodecId(4) / reserved(1) / flags(1) / IN_time(4) / OUT_time(4)，
    时间单位 45 kHz，Length 不含自身。任何对不上的地方都判为解析失败，
    由调用方退回「按主 m2ts 出报告」。
    """
    try:
        raw = mpls.read_bytes()
    except OSError:
        return None
    if len(raw) < 40 or raw[:4] != b"MPLS":
        return None
    pl_start = int.from_bytes(raw[8:12], "big")
    if pl_start < 20 or pl_start + 10 > len(raw):
        return None
    count = int.from_bytes(raw[pl_start + 6:pl_start + 8], "big")
    if not 1 <= count <= 999:
        return None

    pos = pl_start + 10
    items = []
    for _ in range(count):
        if pos + 2 > len(raw):
            return None
        length = int.from_bytes(raw[pos:pos + 2], "big")
        body = pos + 2
        if length < 19 or body + length > len(raw):
            return None
        clip = raw[body:body + 5].decode("ascii", "replace")
        if not clip.isdigit():
            return None
        in_t = int.from_bytes(raw[body + 11:body + 15], "big")
        out_t = int.from_bytes(raw[body + 15:body + 19], "big")
        if out_t <= in_t:
            return None
        items.append((clip, in_t / 45000.0, out_t / 45000.0))
        pos = body + length
    return items


def _pick_playlist(bdmv, main_clip):
    """挑一个最能代表正片的播放列表：含主片 > 时长最长。"""
    best = None
    for mpls in sorted((bdmv / "PLAYLIST").glob("*.mpls")):
        items = _mpls_playitems(mpls)
        if not items:
            continue
        if not all((bdmv / "STREAM" / (c + ".m2ts")).is_file() for c, _i, _o in items):
            continue
        dur = sum(o - i for _c, i, o in items)
        has_main = any(c == main_clip for c, _i, _o in items)
        key = (has_main, dur)
        if best is None or key > best[0]:
            best = (key, {"name": mpls.name, "clips": items})
    return best[1] if best else None


def _disc_size(root, limit=20000):
    total = 0
    seen = 0
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(dirpath, name))
            except OSError:
                pass
            seen += 1
            if seen > limit:
                return total, True
    return total, False


def _protection(root):
    for cand in (root / "AACS", root / "BDMV" / "AACS"):
        if cand.is_dir():
            return "AACS"
    return "None"


def _video_codec(stream):
    codec = (stream.get("codec_name") or "").lower()
    return VIDEO_CODECS.get(codec, codec.upper() or "Unknown")


def _audio_codec(stream):
    codec = (stream.get("codec_name") or "").lower()
    profile = (stream.get("profile") or "").upper()
    if codec == "dts":
        if "MA" in profile:
            return "DTS-HD Master Audio"
        if "HRA" in profile or "HIGH RES" in profile:
            return "DTS-HD High-Res Audio"
        if "EXPRESS" in profile:
            return "DTS Express"
    name = AUDIO_CODECS.get(codec, codec.upper() or "Unknown")
    if "ATMOS" in profile or "ATMOS" in (stream.get("tags") or {}).get("title", "").upper():
        name += " / Atmos"
    return name


def _video_desc(stream):
    h = stream.get("height") or 0
    w = stream.get("width") or 0
    parts = ["%dp" % h if h else "?"]
    fps = _fps(stream.get("r_frame_rate"))
    if fps:
        parts.append("%.3f fps" % fps)
    if w and h:
        ar = float(w) / h
        if abs(ar - 16 / 9.0) < 0.03:
            parts.append("16:9")
        elif abs(ar - 4 / 3.0) < 0.03:
            parts.append("4:3")
        else:
            parts.append("%.2f:1" % ar)
    profile = (stream.get("profile") or "").strip()
    codec = (stream.get("codec_name") or "").lower()
    if profile:
        desc = profile if profile.lower().endswith("profile") else profile + " Profile"
        level = stream.get("level")
        try:
            if level not in (None, -99):
                lv = int(level)
                # HEVC 的 general_level_idc = 30 × level，H.264 是 10 × level
                if codec == "hevc":
                    desc += " %.1f" % (lv / 30.0)
                elif codec == "h264":
                    desc += " %.1f" % (lv / 10.0)
                else:
                    desc += " %d" % lv
        except (TypeError, ValueError):
            pass
        parts.append(desc)
    return " / ".join(parts)


def _audio_desc(stream):
    parts = []
    layout = (stream.get("channel_layout") or "").strip()
    if layout:
        parts.append(layout.replace("(side)", "").replace("(back)", "")
                     .replace("(wide)", "").replace("(Bitstream)", "")
                     .replace("mono", "1.0").replace("stereo", "2.0"))
    elif stream.get("channels"):
        ch = int(stream["channels"])
        parts.append({1: "Mono", 2: "Stereo", 6: "5.1", 8: "7.1"}.get(ch, "%d ch" % ch))
    try:
        sr = int(stream.get("sample_rate") or 0)
    except (TypeError, ValueError):
        sr = 0
    if sr:
        parts.append("%d kHz" % (sr // 1000))
    bits = stream.get("bits_per_raw_sample") or stream.get("bits_per_sample")
    try:
        bits = int(bits)
    except (TypeError, ValueError):
        bits = 0
    if bits > 0:
        parts.append("%d-bit" % bits)
    return " / ".join(parts)


def _row(cols, widths):
    """按列宽排版；widths 比 cols 少一项时，最后一项不补齐（占满剩余）。"""
    out = []
    for i, col in enumerate(cols):
        w = widths[i] if i < len(widths) else 0
        out.append(str(col) if w <= 0 else str(col).ljust(w))
    return "".join(out).rstrip()


def _external_bdinfo(path):
    cmd = shlex.split(config.BDINFO_CMD)
    rc, out, err = shots.run(cmd + [str(path)], timeout=600)
    if rc != 0 or not out.strip():
        raise MediaInfoError((err.strip() or "外部 BDInfo 命令执行失败")[-400:])
    return out.strip() + "\n"


def bdinfo_text(path):
    """生成 BDInfo 版式报告；只对 BDMV/STREAM 目录结构有效。"""
    if not config.ENABLE_BDINFO:
        raise MediaInfoError("BDInfo 未启用（ENABLE_BDINFO=0）")
    if config.BDINFO_CMD:
        return _external_bdinfo(path)

    layout = bluray_layout(path)
    if not layout:
        raise NotBluRay("不是蓝光原盘目录（缺少 BDMV/STREAM 结构），改用 MediaInfo")
    bdmv, root = layout
    main = Path(path).resolve()
    main_clip = main.stem

    playlist = _pick_playlist(bdmv, main_clip)
    if playlist:
        clips = [(c, o - i) for c, i, o in playlist["clips"]]
        pl_name = playlist["name"]
    else:
        clips = [(main_clip, 0.0)]
        pl_name = "%s.MPLS (n/a)" % main_clip

    # 每个 clip 的时长优先用 ffprobe 实测，读不到才退回 playitem 的 IN/OUT
    rows = []
    total_size = 0
    total_dur = 0.0
    for clip, pl_dur in clips:
        m2ts = bdmv / "STREAM" / ("%s.m2ts" % clip)
        if not m2ts.is_file():
            continue
        size = m2ts.stat().st_size
        dur = _duration(m2ts) or pl_dur
        rows.append({"name": m2ts.name, "in": total_dur, "dur": dur, "size": size})
        total_size += size
        total_dur += dur
    if not rows:
        raise MediaInfoError("播放列表里的 m2ts 都不存在")

    main_row = max(rows, key=lambda r: r["size"])
    streams = shots.probe_json(bdmv / "STREAM" / main_row["name"],
                               ["-show_format", "-show_streams"])
    fmt = streams.get("format") or {}
    slist = streams.get("streams") or []

    total_bitrate = total_size * 8 / total_dur if total_dur else 0.0
    if not total_bitrate:
        total_bitrate = float(fmt.get("bit_rate") or 0)
    # 单条流的码率按主片自身算，避免多段播放列表把总量摊到视频上
    clip_bitrate = float(fmt.get("bit_rate") or 0)
    if not clip_bitrate and main_row["dur"]:
        clip_bitrate = main_row["size"] * 8 / main_row["dur"]

    videos = [s for s in slist if s.get("codec_type") == "video"]
    audios = [s for s in slist if s.get("codec_type") == "audio"]
    subs = [s for s in slist if s.get("codec_type") == "subtitle"]

    def br(s):
        try:
            return float(s.get("bit_rate") or 0)
        except (TypeError, ValueError):
            return 0.0

    known = sum(br(s) for s in audios + subs)
    # 容器里大多没有逐流码率：把「主片总码率 − 其余已知流」全归给分辨率最高的视频流，
    # 其余视频流（PiP/花絮）没有实测值就留空，不编数字
    vbits = [br(s) for s in videos]
    if 0.0 in vbits and clip_bitrate:
        rest = clip_bitrate - known - sum(vbits)
        main_i = max(range(len(videos)),
                     key=lambda i: (videos[i].get("width") or 0) * (videos[i].get("height") or 0))
        if rest > 0 and not vbits[main_i]:
            vbits[main_i] = rest
    disc_size, truncated = _disc_size(root)
    protection = _protection(root)

    lines = ["DISC INFO:", ""]
    lines.append("Disc Title:     %s" % root.name)
    lines.append("Disc Size:      %s bytes" % "{:,}".format(disc_size))
    lines.append("Protection:     %s" % protection)
    lines.append("BDInfo:         shotsvc built-in (%s)" % config.VERSION)
    if truncated:
        lines.append("Note:           disc size truncated at 20000 files")
    lines += ["", "PLAYLIST REPORT:", ""]
    lines.append("Name:                   %s" % pl_name)
    lines.append("Length:                 %s (h:m:s.ms)" % _hhmmssms(total_dur))
    lines.append("Size:                   %s bytes" % "{:,}".format(total_size))
    lines.append("Total Bitrate:          %.2f Mbps"
                 % (total_bitrate / 1e6 if total_bitrate else 0.0))
    lines += ["", "VIDEO:", ""]
    lines.append(_row(["Codec", "Bitrate", "Description"], [24, 20]))
    lines.append(_row(["-" * 5, "-" * 7, "-" * 11], [24, 20]))
    for s, bit in zip(videos, vbits):
        kbps = "-" if not bit else "%s kbps" % "{:,}".format(int(round(bit / 1000)))
        lines.append(_row([_video_codec(s), kbps, _video_desc(s)], [24, 20]))

    if audios:
        lines += ["", "AUDIO:", ""]
        lines.append(_row(["Codec", "Language", "Bitrate", "Description"],
                          [32, 16, 16]))
        lines.append(_row(["-" * 5, "-" * 8, "-" * 7, "-" * 11], [32, 16, 16]))
        for s in audios:
            lines.append(_row([_audio_codec(s),
                               _lang((s.get("tags") or {}).get("language")),
                               "%s kbps" % "{:,}".format(int(round(br(s) / 1000))),
                               _audio_desc(s)], [32, 16, 16]))

    if subs:
        lines += ["", "SUBTITLES:", ""]
        lines.append(_row(["Codec", "Language", "Description"], [32, 16]))
        lines.append(_row(["-" * 5, "-" * 8, "-" * 11], [32, 16]))
        for s in subs:
            lines.append(_row([SUB_CODECS.get((s.get("codec_name") or "").lower(),
                                              (s.get("codec_name") or "").upper()),
                               _lang((s.get("tags") or {}).get("language")),
                               (s.get("tags") or {}).get("title", "")], [32, 16]))

    lines += ["", "FILES:", ""]
    lines.append(_row(["Name", "Time In", "Length", "Size", "Total Bitrate"],
                      [16, 16, 16, 18]))
    lines.append(_row(["-" * 4, "-" * 7, "-" * 6, "-" * 4, "-" * 13],
                      [16, 16, 16, 18]))
    for r in rows:
        kbps = int(round(r["size"] * 8 / r["dur"] / 1000)) if r["dur"] else 0
        lines.append(_row([r["name"], _hhmmssms(r["in"]), _hhmmssms(r["dur"]),
                           "{:,}".format(r["size"]), "{:,}".format(kbps)],
                          [16, 16, 16, 18]))
    return "\n".join(lines) + "\n"
