
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel
from urllib.parse import urlparse
import yt_dlp
import os
import shutil
import tempfile
import glob

app = FastAPI(
    title="VexVid API",
    description="Shared video processing engine",
    version="0.4.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://vexvid.pages.dev"
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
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


class AnalyzeRequest(BaseModel):
    url: str


class DownloadRequest(BaseModel):
    url: str
    quality: str = "best"


def detect_platform(url):
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()

        if parsed.scheme != "https" or not host:
            return None

        for domain, name in PLATFORMS.items():
            if host == domain or host.endswith("." + domain):
                return name

    except Exception:
        return None

    return None


@app.get("/")
def home():
    return {
        "name": "VexVid API",
        "status": "running",
        "version": "0.4.0"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.post("/api/analyze")
def analyze_video(request: AnalyzeRequest):
    url = request.url.strip()
    platform = detect_platform(url)

    if not platform:
        raise HTTPException(
            status_code=400,
            detail="Unsupported or invalid URL"
        )

    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20
    }

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)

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
                "filesize": item.get("filesize") or item.get("filesize_approx"),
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

    except Exception as error:
        raise HTTPException(
            status_code=422,
            detail="Could not extract video: " + str(error)[:300]
        )


@app.post("/api/download")
def download_video(request: DownloadRequest):
    url = request.url.strip()
    platform = detect_platform(url)

    if not platform:
        raise HTTPException(
            status_code=400,
            detail="Unsupported or invalid URL"
        )

    quality_map = {
        "sd": 480,
        "720": 720,
        "1080": 1080
    }

    quality = request.quality.lower().strip()

    if quality not in ("sd", "720", "1080", "best"):
        raise HTTPException(
            status_code=400,
            detail="Invalid quality. Choose sd, 720, 1080 or best"
        )

    if quality == "best":
        format_selector = "best[acodec!=none]/best"
    else:
        height = quality_map[quality]
        format_selector = (
            f"best[height<={height}][acodec!=none]/"
            f"best[height<={height}]"
        )

    temp_dir = tempfile.mkdtemp(prefix="vexvid_")

    options = {
        "format": format_selector,
        "outtmpl": os.path.join(temp_dir, "%(title).80s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "max_filesize": 200 * 1024 * 1024,
        "merge_output_format": "mp4"
    }

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.extract_info(url, download=True)

        files = glob.glob(os.path.join(temp_dir, "*"))

        if not files:
            raise Exception("Downloaded file not found")

        filepath = max(files, key=os.path.getsize)

        if os.path.getsize(filepath) > 200 * 1024 * 1024:
            raise Exception("Video exceeds the 200 MB limit")

        filename = os.path.basename(filepath)

        return FileResponse(
            path=filepath,
            filename=filename,
            media_type="video/mp4",
            background=BackgroundTask(
                shutil.rmtree,
                temp_dir,
                ignore_errors=True
            )
        )

    except Exception as error:
        shutil.rmtree(temp_dir, ignore_errors=True)

        raise HTTPException(
            status_code=422,
            detail="Download failed: " + str(error)[:300]
        )
