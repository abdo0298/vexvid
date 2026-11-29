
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

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("vexvid")

app = FastAPI(
    title="VexVid API",
    description="Shared video processing engine",
    version="0.6.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://vexvid.pages.dev"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"]
)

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

request_history = defaultdict(deque)
rate_lock = Lock()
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


class AnalyzeRequest(BaseModel):
    url: str = Field(min_length=10, max_length=2048)


class DownloadRequest(BaseModel):
    url: str = Field(min_length=10, max_length=2048)
    quality: str = Field(default="best", max_length=10)


@app.get("/")
def home():
    return {
        "name": "VexVid API",
        "status": "running",
        "version": "0.6.0"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


def get_video_info(url):
    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False)


def extract_qualities(info):
    heights = set()

    for item in info.get("formats", []):
        if item.get("vcodec") == "none":
            continue

        height = item.get("height")

        if isinstance(height, int) and height >= 144:
            heights.add(height)

    return sorted(heights, reverse=True)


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

    try:
        info = get_video_info(url)

        if not info:
            raise Exception("Video information unavailable")

        qualities = extract_qualities(info)

        return {
            "success": True,
            "platform": platform,
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "available_qualities": qualities
        }

    except HTTPException:
        raise

    except Exception:
        logger.exception("Video analysis failed")

        raise HTTPException(
            status_code=422,
            detail="Could not analyze this video. Please try another link."
        )


def cleanup_download(temp_dir):
    shutil.rmtree(temp_dir, ignore_errors=True)
    download_semaphore.release()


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

    quality = request.quality.strip().lower()

    if quality != "best":
        try:
            height = int(quality)
            if height < 144 or height > 4320:
                raise ValueError()
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Invalid video quality"
            )

    if not download_semaphore.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail="VexVid is busy. Please try again shortly."
        )

    temp_dir = tempfile.mkdtemp(prefix="vexvid_")

    try:
        if quality == "best":
            format_selector = "bestvideo+bestaudio/best"
        else:
            format_selector = (
                f"bestvideo[height<={height}]+bestaudio/"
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
            ydl.extract_info(url, download=True)

        files = [
            path for path in glob.glob(
                os.path.join(temp_dir, "*")
            )
            if os.path.isfile(path)
            and not path.endswith((".part", ".ytdl"))
        ]

        if not files:
            raise Exception("Downloaded file not found")

        filepath = max(files, key=os.path.getsize)
        file_size = os.path.getsize(filepath)

        if file_size == 0 or file_size > MAX_FILE_SIZE:
            raise Exception("Invalid downloaded file size")

        return FileResponse(
            path=filepath,
            filename=os.path.basename(filepath),
            media_type="application/octet-stream",
            background=BackgroundTask(
                cleanup_download,
                temp_dir
            )
        )

    except Exception:
        logger.exception("Video download failed")

        shutil.rmtree(temp_dir, ignore_errors=True)
        download_semaphore.release()

        raise HTTPException(
            status_code=422,
            detail="Download failed. Please try another quality or video."
        )
