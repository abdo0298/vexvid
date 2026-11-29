
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field
from urllib.parse import urlparse
from collections import defaultdict, deque
from threading import Lock, BoundedSemaphore
from typing import Optional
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
    version="0.9.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://vexvid.pages.dev"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
    expose_headers=["Content-Length", "Content-Disposition"]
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
STANDARD_QUALITIES = [2160, 1440, 1080, 720, 480, 360, 240]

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
        raise HTTPException(status_code=400, detail="Invalid URL")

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
    source_height: Optional[int] = Field(
        default=None,
        ge=200,
        le=10000
    )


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


def get_quality_map(info):
    available_heights = set()

    for item in info.get("formats", []):
        if item.get("vcodec") == "none":
            continue

        height = item.get("height")

        if isinstance(height, int) and height >= 200:
            available_heights.add(height)

    quality_map = {}

    for actual_height in available_heights:
        standard = min(
            STANDARD_QUALITIES,
            key=lambda value: (abs(value - actual_height), -value)
        )

        current = quality_map.get(standard)

        if (
            current is None
            or abs(actual_height - standard)
            < abs(current - standard)
        ):
            quality_map[standard] = actual_height

    return quality_map


def get_quality_size(info, actual_height):
    sizes = []

    for item in info.get("formats", []):
        if item.get("vcodec") == "none":
            continue

        if item.get("height") != actual_height:
            continue

        size = item.get("filesize") or item.get("filesize_approx")

        if isinstance(size, (int, float)) and size > 0:
            sizes.append(int(size))

    if sizes:
        return max(sizes)

    fallback = info.get("filesize") or info.get("filesize_approx")

    if isinstance(fallback, (int, float)) and fallback > 0:
        return int(fallback)

    return None


def format_quality_list(info, quality_map):
    result = []

    for standard, actual in sorted(
        quality_map.items(),
        reverse=True
    ):
        result.append({
            "value": str(standard),
            "label": f"{standard}p",
            "source_height": actual,
            "size_bytes": get_quality_size(info, actual)
        })

    return result


@app.get("/")
def home():
    return {
        "name": "VexVid API",
        "status": "running",
        "version": "0.9.0"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.post("/api/analyze")
def analyze_video(
    request: AnalyzeRequest,
    http_request: Request
):
    check_rate_limit(get_client_ip(http_request), "analyze")

    url = request.url.strip()
    platform = validate_url(url)

    try:
        info = get_video_info(url)

        if not info:
            raise Exception("Video information unavailable")

        quality_map = get_quality_map(info)

        return {
            "success": True,
            "platform": platform,
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "filesize": (
                info.get("filesize")
                or info.get("filesize_approx")
            ),
            "available_qualities": format_quality_list(
                info,
                quality_map
            )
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
    check_rate_limit(get_client_ip(http_request), "download")

    url = request.url.strip()
    validate_url(url)

    quality = request.quality.strip().lower()

    if quality != "best":
        try:
            standard_height = int(quality)

            if standard_height not in STANDARD_QUALITIES:
                raise ValueError()

        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Invalid video quality"
            )
    else:
        standard_height = None

    if request.source_height is not None and standard_height is None:
        raise HTTPException(
            status_code=400,
            detail="A standard quality must be provided with source_height."
        )

    if not download_semaphore.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail="VexVid is busy. Please try again shortly."
        )

    temp_dir = None

    try:
        info = get_video_info(url)

        if not info:
            raise Exception("Video information unavailable")

        if quality == "best":
            format_selector = "bestvideo+bestaudio/best"

        else:
            quality_map = get_quality_map(info)

            if request.source_height is not None:
                actual_height = request.source_height

                if quality_map.get(standard_height) != actual_height:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "The selected video quality is no longer "
                            "available. Please analyze the video again."
                        )
                    )
            else:
                actual_height = quality_map.get(standard_height)

                if actual_height is None:
                    raise HTTPException(
                        status_code=404,
                        detail="Requested quality is unavailable."
                    )

            logger.info(
                "Selected quality: %sp, actual source height: %sp",
                standard_height,
                actual_height
            )

            format_selector = (
                f"bestvideo[height={actual_height}]+bestaudio/"
                f"best[height={actual_height}]"
            )

        temp_dir = tempfile.mkdtemp(prefix="vexvid_")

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
            path for path in glob.glob(os.path.join(temp_dir, "*"))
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
            background=BackgroundTask(cleanup_download, temp_dir)
        )

    except HTTPException:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)

        download_semaphore.release()
        raise

    except Exception:
        logger.exception("Video download failed")

        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)

        download_semaphore.release()

        raise HTTPException(
            status_code=422,
            detail="Download failed. Please try another video or quality."
        )
