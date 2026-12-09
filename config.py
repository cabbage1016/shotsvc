"""集中配置：全部通过环境变量控制，并提供首次启动自动生成密码。"""
import os
import secrets
from pathlib import Path

TRUE = {"1", "true", "yes", "on"}


def _env(name, default=""):
    v = os.environ.get(name)
    return default if v is None or v == "" else v


def _int(name, default):
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _bool(name, default=False):
    return _env(name, "1" if default else "0").lower() in TRUE


# ---------- 路径 ----------
DATA_DIR = Path(_env("DATA_DIR", "/data")).resolve()
CACHE_DIR = Path(_env("CACHE_DIR", str(DATA_DIR / "cache"))).resolve()

_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/wqy",     # Debian / Ubuntu
    "/usr/share/fonts/wqy-zenhei",       # Alpine
    "/usr/share/fonts/wqy-microhei",     # Alpine
    "/usr/share/fonts/opentype/noto",    # Noto CJK
]


def _detect_fonts_dir():
    env = _env("FONTS_DIR")
    if env:
        return Path(env)
    for cand in _FONT_CANDIDATES:
        p = Path(cand)
        if p.is_dir() and any(p.glob("*.tt*")):
            return p
    return Path("/usr/share/fonts")


FONTS_DIR = _detect_fonts_dir()

_raw_dirs = _env("DOWNLOAD_DIRS") or _env("DOWNLOAD_DIR") or "/downloads"
DOWNLOAD_DIRS = []
for item in _raw_dirs.split(":"):
    item = item.strip()
    if not item:
        continue
    p = Path(item).resolve()
    if p.is_dir():
        DOWNLOAD_DIRS.append(p)
if not DOWNLOAD_DIRS:
    # 保持服务可启动，界面会提示没有可读目录
    DOWNLOAD_DIRS = [Path("/downloads")]

CACHE_DIR.mkdir(parents=True, exist_ok=True)

# ---------- 截图参数 ----------
THUMB_COUNT = max(1, _int("THUMB_COUNT", 24))
THUMB_WORKERS = max(1, _int("THUMB_WORKERS", 3))
THUMB_WIDTH = max(80, _int("THUMB_WIDTH", 320))
SHOT_WIDTH = max(320, _int("SHOT_WIDTH", 1920))
SHOT_QUALITY = min(31, max(1, _int("SHOT_QUALITY", 2)))
SUBTITLE_FONT = _env("SUBTITLE_FONT", "WenQuanYi Zen Hei")
SUBTITLE_FONT_SIZE = _int("SUBTITLE_FONT_SIZE", 20)
DEFAULT_SHOT_COUNT = max(1, _int("DEFAULT_SHOT_COUNT", 3))

# ---------- 访问密码 ----------
PASSWORD_FILE = Path(_env("SHOTS_PASSWORD_FILE", str(DATA_DIR / "password")))
GENERATED_PASSWORD = None


def _resolve_password():
    """优先级：环境变量 > 密码文件 > 自动生成（写入文件）"""
    env_pwd = _env("SHOTS_PASSWORD")
    if env_pwd:
        return env_pwd, False
    if PASSWORD_FILE.is_file():
        text = PASSWORD_FILE.read_text(encoding="utf-8").strip()
        if text:
            return text, False
    pwd = secrets.token_urlsafe(9)
    PASSWORD_FILE.parent.mkdir(parents=True, exist_ok=True)
    PASSWORD_FILE.write_text(pwd + "\n", encoding="utf-8")
    try:
        PASSWORD_FILE.chmod(0o600)
    except OSError:
        pass
    return pwd, True


PASSWORD, GENERATED_PASSWORD = _resolve_password()

SECRET_KEY = _env("SECRET_KEY") or secrets.token_hex(16)

# ---------- 登录保护 ----------
LOGIN_MAX_FAILS = _int("LOGIN_MAX_FAILS", 5)
LOGIN_LOCK_SECONDS = _int("LOGIN_LOCK_SECONDS", 60)
TRUST_PROXY = _bool("TRUST_PROXY", False)

# ---------- 媒体信息（MediaInfo / BDInfo） ----------
ENABLE_MEDIAINFO = _bool("ENABLE_MEDIAINFO", True)
ENABLE_BDINFO = _bool("ENABLE_BDINFO", True)
MEDIAINFO_BIN = _env("MEDIAINFO_BIN", "mediainfo")
# 有外部 BDInfo 命令行时优先用它（输出原样返回），留空则用内置 BDMV 解析
BDINFO_CMD = _env("BDINFO_CMD")

# ---------- 可选：qBittorrent 面板信息 ----------
QB_URL = _env("QB_URL").rstrip("/")
QB_USERNAME = _env("QB_USERNAME", "admin")
QB_PASSWORD = _env("QB_PASSWORD")

APP_NAME = _env("APP_NAME", "发种截图工具")
VERSION = "2.5.1"
