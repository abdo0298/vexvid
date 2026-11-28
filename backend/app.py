
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field
from urllib.parse import urlparse
from collections import defaultdict, deque
from threading import Lock, BoundedSemaphore
import yt_dlp
import os
import shutil
import tempfile
import glob
import time
import logging

# -----------------------------
# Application
# -----------------------------

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("vexvid")

app = FastAPI(
    title="VexVid API",
    description="Shared video processing engine",
    version="0.5.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://vexvid.pages.dev"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"]
)

# -----------------------------
# Supported platforms
# -----------------------------

PLATFORMS = {
    "instagram.com": "Instagram",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook",
    "tiktok.com": "TikTok",
    "x.com": "X",
    "twitter.com": "X",
    "pinterest.com": "Pinterest",
    "pin.it": "Pinterest"
}

MAX_FILE_SIZE = 200 * 1024 * 1024

# -----------------------------
# Request protection
# -----------------------------

request_history = defaultdict(deque)
rate_lock = Lock()

# One active download at a time
download_semaphore = BoundedSemaphore(1)


def check_rate_limit(ip, action):
    limits = {
        "analyze": (20, 60),
        "download": (3, 60)
    }

    maximum, period = limits[action]
    now = time.time()

    with rate_lock:
        history = request_history[(ip, action)]

        while history and now - history[0] > period:
            history.popleft()

        if len(history) >= maximum:
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please wait and try again."
            )

        history.append(now)


def get_client_ip(request):
    if request.client:
        return request.client.host

    return "unknown"


# -----------------------------
# URL validation
# -----------------------------

def detect_platform(url):
    try:
        parsed = urlparse(url)

        host = (parsed.hostname or "").lower()

        if parsed.scheme != "https":
            return None

        if not host or parsed.username or parsed.password:
            return None

        if parsed.port not in (None, 443):
            return None

        if not parsed.path:
            return None

        for domain, name in PLATFORMS.items():
            if host == domain or host.endswith("." + domain):
                return name

    except Exception:
        return None

    return None


def validate_url(url):
    if not url or len(url) > 2048:
        raise HTTPException(
            status_code=400,
            detail="Invalid URL"
        )

    platform = detect_platform(url)

    if not platform:
        raise HTTPException(
            status_code=400,
            detail="Unsupported or invalid URL"
        )

    return platform


# -----------------------------
# Request models
# -----------------------------

class AnalyzeRequest(BaseModel):
    url: str = Field(min_length=10, max_length=2048)


class DownloadRequest(BaseModel):
    url: str = Field(min_length=10, max_length=2048)
    quality: str = Field(default="best", max_length=10)


# -----------------------------
# General routes
# -----------------------------

@app.get("/")
def home():
    return {
        "name": "VexVid API",
        "status": "running",
        "version": "0.5.0"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


# -----------------------------
# Analyze video
# -----------------------------

@app.post("/api/analyze")
def analyze_video(
    request: AnalyzeRequest,
    http_request: Request
):
    check_rate_limit(
        get_client_ip(http_request),
        "analyze"
    )

    url = request.url.strip()
    platform = validate_url(url)

    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20
    }

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(
                url,
                download=False
            )

        if not info:
            raise Exception("Video information unavailable")

        formats = []

        for item in info.get("formats", []):
            if item.get("vcodec") == "none":
                continue

            formats.append({
                "format_id": item.get("format_id"),
                "ext": item.get("ext"),
                "resolution": item.get("resolution"),
                "height": item.get("height"),
                "filesize": (
                    item.get("filesize")
                    or item.get("filesize_approx")
                ),
                "has_audio": item.get("acodec") != "none"
            })

        return {
            "success": True,
            "platform": platform,
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "formats": formats[:20]
        }

    except HTTPException:
        raise

    except Exception:
        logger.exception("Video analysis failed")

        raise HTTPException(
            status_code=422,
            detail="Could not analyze this video. Please try another link."
        )


# -----------------------------
# Temporary file cleanup
# -----------------------------

def cleanup_download(temp_dir):
    shutil.rmtree(temp_dir, ignore_errors=True)
    download_semaphore.release()


# -----------------------------
# Download video
# -----------------------------

@app.post("/api/download")
def download_video(
    request: DownloadRequest,
    http_request: Request
):
    check_rate_limit(
        get_client_ip(http_request),
        "download"
    )

    url = request.url.strip()
    validate_url(url)

    quality_map = {
        "sd": 480,
        "720": 720,
        "1080": 1080
    }

    quality = request.quality.lower().strip()

    if quality not in ("sd", "720", "1080", "best"):
        raise HTTPException(
            status_code=400,
            detail="Invalid quality selection"
        )

    if not download_semaphore.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail="VexVid is busy. Please try again shortly."
        )

    temp_dir = tempfile.mkdtemp(prefix="vexvid_")

    try:
        if quality == "best":
            format_selector = "best[acodec!=none]/best"
        else:
            height = quality_map[quality]

            format_selector = (
                f"best[height<={height}][acodec!=none]/"
                f"best[height<={height}]"
            )

        options = {
            "format": format_selector,
            "outtmpl": os.path.join(
                temp_dir,
                "%(title).80s.%(ext)s"
            ),
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": 30,
            "max_filesize": MAX_FILE_SIZE,
            "merge_output_format": "mp4"
        }

        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.extract_info(
                url,
                download=True
            )

        files = glob.glob(
            os.path.join(temp_dir, "*")
        )

        if not files:
            raise Exception("Downloaded file not found")

        filepath = max(
            files,
            key=os.path.getsize
        )

        file_size = os.path.getsize(filepath)

        if file_size == 0:
            raise Exception("Downloaded file is empty")

        if file_size > MAX_FILE_SIZE:
            raise Exception("Video exceeds the size limit")

        filename = os.path.basename(filepath)

        return FileResponse(
            path=filepath,
            filename=filename,
            media_type="application/octet-stream",
            background=BackgroundTask(
                cleanup_download,
                temp_dir
            )
        )

    except Exception:
        logger.exception("Video download failed")

        shutil.rmtree(
            temp_dir,
            ignore_errors=True
        )

        download_semaphore.release()

        raise HTTPException(
            status_code=422,
            detail="Download failed. Please try another video or quality."
        )
